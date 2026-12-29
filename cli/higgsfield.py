"""Higgsfield image and video generation adapter."""

# Provider adapters intentionally keep parallel lifecycle methods.
# pylint: disable=duplicate-code

from __future__ import annotations

import mimetypes
import os
import time
from typing import Any
from urllib.parse import quote, urlencode
from uuid import uuid4

import urllib3

from .core import (
    CapabilityError,
    ClientConfig,
    HttpProviderError,
    ProviderError,
    ProviderHttpClient,
    Response,
    extract_media_urls,
    validate_workflow_inputs,
)


class Higgsfield(ProviderHttpClient):
    """Client for Higgsfield's asynchronous model API."""

    base_url = "https://api.higgsfield.ai"

    def __init__(
        self,
        api_key: str | list[str] | None = None,
        config: ClientConfig | None = None,
    ):
        key = api_key if api_key is not None else os.environ.get("HIGGSFIELD_API_KEY")
        if key is None:
            raise ValueError("api_key or HIGGSFIELD_API_KEY is required")
        super().__init__("higgsfield", key, config)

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
        endpoint, body = self._payload(
            model, prompt, image, video, workflow, kwargs, record.correlation_id, api_key
        )
        _, response = self._request(
            "POST",
            f"/{endpoint}",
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
            return self._normalize(response, record.correlation_id, body)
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
        record = self.resources.stats.start("submit_async")
        api_key = self._key_for_request()
        endpoint, body = self._payload(
            model, prompt, image, video, workflow, kwargs, record.correlation_id, api_key
        )
        url = f"/{endpoint}?{urlencode({'hf_webhook': webhook})}"
        _, response = self._request(
            "POST",
            url,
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
        return self._normalize(response, record.correlation_id, body)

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
        return self._normalize(response, record.correlation_id)

    def cancel(self, request_id: str) -> Response:
        record = self.resources.stats.find_by_request_id(request_id)
        if record is None:
            record = self.resources.stats.start("cancel")
            self.resources.stats.update(record.correlation_id, request_id=request_id)
        _, response = self._request(
            "POST",
            f"/requests/{quote(request_id, safe='')}/cancel",
            record.correlation_id,
            operation="cancel",
        )
        result = response if isinstance(response, dict) else {}
        result.setdefault("request_id", request_id)
        result.setdefault("status", "canceled")
        self.resources.stats.update(record.correlation_id, status="cancelled", finish=True)
        return self._normalize(result, record.correlation_id)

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
                raise TimeoutError(f"Higgsfield request {request_id} polling timed out")
            response = self._get_status(request_id, correlation_id, api_key)
            status = self._status(response)
            terminal = status in {"completed", "failed", "cancelled"}
            self.resources.stats.update(correlation_id, status=status, finish=terminal)
            if terminal:
                return self._normalize(response, correlation_id, raw_request)
            if self.config.poll_interval > 0:
                time.sleep(min(self.config.poll_interval, max(0, deadline - time.monotonic())))

    def _get_status(self, request_id: str, correlation_id: str, api_key: str) -> Any:
        _, response = self._request(
            "GET",
            f"/requests/{quote(request_id, safe='')}/status",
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
            "Authorization": f"Key {api_key or self._key_for_request()}",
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
        correlation_id: str,
        api_key: str,
    ) -> tuple[str, dict[str, Any]]:
        if video is not None:
            raise CapabilityError("Higgsfield video input is not supported by these workflows")
        requested_workflow = workflow
        if requested_workflow in {"r2v", "reference-to-video"}:
            requested_workflow = "image-to-video"
        validate_workflow_inputs(model, image, video, requested_workflow)
        endpoint = model.strip("/")
        if not endpoint:
            raise ValueError("model endpoint is required")
        if not prompt or not prompt.strip():
            raise ValueError("prompt is required")

        body = dict(kwargs)
        body["prompt"] = prompt
        if image is not None:
            if "image_urls" in body:
                raise ValueError("pass image or image_urls, not both")
            body["image_urls"] = [self._prepare_image(image, correlation_id, api_key)]
        return endpoint, body

    def _prepare_image(
        self,
        image: str | os.PathLike[str],
        correlation_id: str,
        api_key: str,
    ) -> str:
        value = os.fspath(image)
        if value.startswith(("http://", "https://")):
            return value
        if value.startswith("data:"):
            raise CapabilityError("Higgsfield image inputs must be public URLs or local files")

        content_type = mimetypes.guess_type(value)[0] or "application/octet-stream"
        with open(value, "rb") as media_file:
            file_bytes = media_file.read()
        _, upload = self._request(
            "POST",
            "/files/generate-upload-url",
            correlation_id,
            operation="upload_url",
            body={"content_type": content_type},
            api_key=api_key,
        )
        if not isinstance(upload, dict):
            raise ProviderError("Higgsfield upload URL response was invalid")
        try:
            public_url = upload["public_url"]
            upload_url = upload["upload_url"]
            upload_headers = upload["upload_headers"]
        except KeyError as error:
            raise ProviderError("Higgsfield upload response omitted required fields") from error

        self.resources.acquire()
        self.resources.stats.begin_http()
        try:
            self.resources.rate_limit(self.config.requests_per_second)
            response = self.resources.pool.request(
                "PUT",
                upload_url,
                body=file_bytes,
                headers=upload_headers,
                preload_content=True,
            )
            self.resources.stats.record_attempt(correlation_id, response.status)
        except urllib3.exceptions.HTTPError as error:
            raise ProviderError("Higgsfield media upload failed") from error
        finally:
            self.resources.stats.end_http()
            self.resources.release()
        if response.status >= 400:
            raise HttpProviderError(response.status, "Higgsfield media upload failed")
        return str(public_url)

    @staticmethod
    def _request_id(response: Any) -> str:
        try:
            return str(response["request_id"])
        except (KeyError, TypeError) as error:
            raise ProviderError("Higgsfield response did not include a request_id") from error

    @staticmethod
    def _status(response: Any) -> str:
        value = str(response.get("status", "")).lower() if isinstance(response, dict) else ""
        return {
            "queued": "queued",
            "in_progress": "processing",
            "processing": "processing",
            "completed": "completed",
            "failed": "failed",
            "nsfw": "failed",
            "canceled": "cancelled",
            "cancelled": "cancelled",
        }.get(value, "processing")

    @classmethod
    def _normalize(
        cls,
        response: Any,
        correlation_id: str,
        raw_request: Any = None,
    ) -> Response:
        result = response if isinstance(response, dict) else {}
        status = cls._status(result)
        error = result.get("error")
        outputs = {
            key: result[key]
            for key in ("images", "video", "audio", "audios")
            if key in result
        }
        urls = extract_media_urls(outputs) if status == "completed" else []
        media_url = urls[0] if len(urls) == 1 else urls or None
        return Response(
            request_id=str(result.get("request_id")) if result.get("request_id") else None,
            correlation_id=correlation_id,
            status=status,
            result=result if status == "completed" else None,
            error=str(error) if error else None,
            raw_request=raw_request,
            raw_response=response,
            media_url=media_url,
        )
