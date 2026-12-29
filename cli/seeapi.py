"""SeeAPI image and video generation adapter."""

# Provider adapters intentionally keep parallel lifecycle methods.
# pylint: disable=duplicate-code

from __future__ import annotations

import os
import time
from typing import Any
from urllib.parse import quote, urlsplit
from uuid import uuid4

from .core import (
    CapabilityError,
    ClientConfig,
    ProviderError,
    ProviderHttpClient,
    Response,
    extract_media_urls,
    validate_workflow_inputs,
)


class SeeAPI(ProviderHttpClient):
    """Client for SeeAPI's asynchronous image and video API."""

    base_url = "https://api.seeapi.com"

    def __init__(
        self,
        api_key: str | list[str] | None = None,
        config: ClientConfig | None = None,
    ):
        key = api_key if api_key is not None else os.environ.get("SEEAPI_API_KEY")
        if key is None:
            raise ValueError("api_key or SEEAPI_API_KEY is required")
        super().__init__("seeapi", key, config)

    def submit(
        self,
        model: str,
        prompt: str | None = None,
        image: str | os.PathLike[str] | None = None,
        video: str | os.PathLike[str] | None = None,
        workflow: str | None = None,
        *,
        idempotency_key: str | None = None,
        **kwargs: Any,
    ) -> Response:
        record = self.resources.stats.start("submit")
        api_key = self._key_for_request()
        body = self._payload(model, prompt, image, video, workflow, kwargs)
        _, response = self._request(
            "POST",
            "/v1/generations",
            record.correlation_id,
            operation="submit",
            body=body,
            api_key=api_key,
            idempotency_key=idempotency_key or str(uuid4()),
        )
        request_id = self._request_id(response)
        status = self._status(response)
        self.resources.stats.update(record.correlation_id, request_id=request_id, status=status)
        if status in {"completed", "failed", "cancelled"}:
            self.resources.stats.update(record.correlation_id, finish=True)
            return self._normalize(response, record.correlation_id, body, request_id)
        return self._poll(request_id, record.correlation_id, api_key, body)

    def submit_async(
        self,
        model: str,
        webhook: str,
        prompt: str | None = None,
        image: str | os.PathLike[str] | None = None,
        video: str | os.PathLike[str] | None = None,
        workflow: str | None = None,
        *,
        idempotency_key: str | None = None,
        **kwargs: Any,
    ) -> Response:
        if not webhook:
            raise ValueError("webhook is required")
        if "callback_url" in kwargs:
            raise ValueError("pass webhook or callback_url, not both")
        record = self.resources.stats.start("submit_async")
        api_key = self._key_for_request()
        body = self._payload(model, prompt, image, video, workflow, kwargs)
        body["callback_url"] = webhook
        _, response = self._request(
            "POST",
            "/v1/generations",
            record.correlation_id,
            operation="submit_async",
            body=body,
            api_key=api_key,
            idempotency_key=idempotency_key or str(uuid4()),
        )
        request_id = self._request_id(response)
        status = self._status(response)
        self.resources.stats.update(
            record.correlation_id,
            request_id=request_id,
            status=status,
            finish=status in {"completed", "failed", "cancelled"},
        )
        return self._normalize(response, record.correlation_id, body, request_id)

    def status(self, request_id: str) -> Response:
        record = self.resources.stats.find_by_request_id(request_id)
        if record is None:
            record = self.resources.stats.start("status")
            self.resources.stats.update(record.correlation_id, request_id=request_id)
        response = self._get_status(request_id, record.correlation_id, self._key_for_request())
        status = self._status(response)
        self.resources.stats.update(
            record.correlation_id,
            status=status,
            finish=status in {"completed", "failed", "cancelled"},
        )
        return self._normalize(response, record.correlation_id, request_id=request_id)

    def cancel(self, request_id: str) -> Response:
        del request_id
        raise CapabilityError("SeeAPI task cancellation is not documented")

    def _poll(
        self,
        request_id: str,
        correlation_id: str,
        api_key: str,
        raw_request: Any,
    ) -> Response:
        deadline = time.monotonic() + self.config.poll_timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                self.resources.stats.update(correlation_id, status="failed", error="polling timeout", finish=True)
                raise TimeoutError(f"SeeAPI task {request_id} polling timed out")
            response = self._get_status(request_id, correlation_id, api_key)
            status = self._status(response)
            terminal = status in {"completed", "failed", "cancelled"}
            self.resources.stats.update(correlation_id, status=status, finish=terminal)
            if terminal:
                return self._normalize(response, correlation_id, raw_request, request_id)
            if self.config.poll_interval > 0:
                time.sleep(min(self.config.poll_interval, max(0, deadline - time.monotonic())))

    def _get_status(self, request_id: str, correlation_id: str, api_key: str) -> Any:
        _, response = self._request(
            "GET",
            f"/v1/generations/{quote(request_id, safe='')}",
            correlation_id,
            operation="status",
            api_key=api_key,
        )
        return response

    def _request(
        self,
        method: str,
        path: str,
        correlation_id: str,
        *,
        operation: str,
        body: dict[str, Any] | None = None,
        api_key: str | None = None,
        idempotency_key: str | None = None,
    ) -> tuple[int, Any]:
        headers = {
            "Authorization": f"Bearer {api_key or self._key_for_request()}",
            "Content-Type": "application/json",
            "X-Correlation-ID": correlation_id,
        }
        if idempotency_key is not None:
            headers["Idempotency-Key"] = idempotency_key
        return self.request_json(
            method,
            f"{self.base_url}{path}",
            body=body,
            headers=headers,
            correlation_id=correlation_id,
            operation=operation,
        )

    def _payload(
        self,
        model: str,
        prompt: str | None,
        image: str | os.PathLike[str] | None,
        video: str | os.PathLike[str] | None,
        workflow: str | None,
        kwargs: dict[str, Any],
    ) -> dict[str, Any]:
        if not isinstance(model, str) or not model.strip():
            raise ValueError("model is required")
        selected_workflow, endpoint = self._select_workflow(model, image, video, workflow)
        if not isinstance(prompt, str) or not prompt.strip():
            raise ValueError("prompt is required")

        payload = dict(kwargs)
        callback_url = payload.pop("callback_url", None)
        input_fields = payload.pop("input", {})
        if not isinstance(input_fields, dict):
            raise ValueError("input must be an object")
        inputs = {**input_fields, **payload}
        prompt = prompt if prompt is not None else inputs.get("prompt")
        if not isinstance(prompt, str) or not prompt.strip():
            raise ValueError("prompt is required")
        inputs["prompt"] = prompt

        if selected_workflow in {"image-to-image", "edit"}:
            self._add_url_input(inputs, "input_images", image)
        elif selected_workflow == "reference-to-video":
            self._add_url_input(inputs, "reference_images", image)
            self._add_video_reference(inputs, model, video)
            if not any(
                inputs.get(field)
                for field in (
                    "reference_images",
                    "reference_video",
                    "reference_video_urls",
                    "reference_audio",
                    "reference_audio_urls",
                    "reference_file_urls",
                    "reference_link_urls",
                )
            ):
                raise CapabilityError("reference-to-video requires at least one reference")
        elif image is not None or video is not None:
            raise CapabilityError(f"{selected_workflow} does not accept image or video inputs")

        self._validate_media_fields(inputs)
        body = {
            "model": model,
            "endpoint": endpoint,
            "provider": "seeapi",
            "input": inputs,
        }
        if callback_url is not None:
            body["callback_url"] = callback_url
        return body

    @staticmethod
    def _select_workflow(
        model: str,
        image: str | os.PathLike[str] | None,
        video: str | os.PathLike[str] | None,
        workflow: str | None,
    ) -> tuple[str, str]:
        if workflow in {"r2v", "reference-to-video"}:
            selected = "reference-to-video"
        else:
            selected = validate_workflow_inputs(model, image, video, workflow)

        endpoints = {
            "text-to-image": "text-to-image",
            "image-to-image": "image-edit",
            "edit": "image-edit",
            "text-to-video": "text-to-video",
            "reference-to-video": "reference-to-video",
        }
        if workflow is None and image is None and video is None and model.lower() in {"wan-3-0", "magi-2"}:
            selected = "text-to-video"
        try:
            return selected, endpoints[selected]
        except KeyError as error:
            raise CapabilityError(f"SeeAPI does not support the {selected} workflow") from error

    @classmethod
    def _add_url_input(
        cls,
        inputs: dict[str, Any],
        field: str,
        media: str | os.PathLike[str] | None,
    ) -> None:
        if media is None:
            return
        if field in inputs:
            raise ValueError(f"pass image or input.{field}, not both")
        inputs[field] = [cls._public_url(media)]

    @classmethod
    def _add_video_reference(
        cls,
        inputs: dict[str, Any],
        model: str,
        video: str | os.PathLike[str] | None,
    ) -> None:
        if video is None:
            return
        field = "reference_video_urls" if model.lower() == "wan-3-0" else "reference_video"
        if field in inputs:
            raise ValueError(f"pass video or input.{field}, not both")
        url = cls._public_url(video)
        inputs[field] = [url] if field.endswith("_urls") else url

    @staticmethod
    def _public_url(media: str | os.PathLike[str]) -> str:
        value = os.fspath(media)
        parsed = urlsplit(value)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise CapabilityError("SeeAPI media inputs must be publicly accessible HTTP(S) URLs")
        return value

    @classmethod
    def _validate_media_fields(cls, inputs: dict[str, Any]) -> None:
        for field in (
            "input_images",
            "reference_images",
            "reference_video_urls",
            "reference_audio_urls",
            "reference_file_urls",
            "reference_link_urls",
        ):
            values = inputs.get(field)
            if values is None:
                continue
            if not isinstance(values, (list, tuple)):
                raise ValueError(f"input.{field} must be a list of public URLs")
            inputs[field] = [cls._public_url(value) for value in values]
        for field in ("reference_video", "reference_audio"):
            value = inputs.get(field)
            if value is not None:
                inputs[field] = cls._public_url(value)

    @staticmethod
    def _generation(response: Any) -> dict[str, Any]:
        if not isinstance(response, dict) or not isinstance(response.get("generation"), dict):
            raise ProviderError("SeeAPI response omitted a valid generation object")
        generation = response["generation"]
        if not isinstance(generation.get("status"), str):
            raise ProviderError("SeeAPI generation omitted its task status")
        return generation

    @classmethod
    def _request_id(cls, response: Any) -> str:
        generation = cls._generation(response)
        request_id = generation.get("id")
        if not isinstance(request_id, str) or not request_id:
            raise ProviderError("SeeAPI generation omitted its task ID")
        return request_id

    @classmethod
    def _status(cls, response: Any) -> str:
        status = cls._generation(response)["status"].lower()
        statuses = {
            "processing": "processing",
            "succeeded": "completed",
            "failed": "failed",
            "canceled": "cancelled",
            "cancelled": "cancelled",
            "refunded": "failed",
            "expired": "failed",
        }
        try:
            return statuses[status]
        except KeyError as error:
            raise ProviderError(f"SeeAPI returned unrecognized task status: {status}") from error

    @classmethod
    def _normalize(
        cls,
        response: Any,
        correlation_id: str,
        raw_request: Any = None,
        request_id: str | None = None,
    ) -> Response:
        generation = cls._generation(response)
        status = cls._status(response)
        request_id = request_id or cls._request_id(response)
        result = generation.get("result") if status == "completed" else None
        urls = extract_media_urls(result) if result is not None else []
        media_url = urls[0] if len(urls) == 1 else urls or None
        error = generation.get("error") or generation.get("failure_reason")
        if isinstance(error, dict):
            error = error.get("message") or error.get("detail") or str(error)
        if not error and status == "failed":
            error = f"SeeAPI task ended with status {generation['status']}"
        return Response(
            request_id=request_id,
            correlation_id=correlation_id,
            status=status,
            result=result,
            error=str(error) if error else None,
            raw_request=raw_request,
            raw_response=response,
            media_url=media_url,
        )
