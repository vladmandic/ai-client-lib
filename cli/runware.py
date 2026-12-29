"""Runware image and video generation adapter."""

# Provider adapters intentionally keep parallel lifecycle methods.
# pylint: disable=duplicate-code

from __future__ import annotations

import os
import time
from typing import Any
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


class Runware(ProviderHttpClient):
    """Client for Runware's unified image and video API."""

    base_url = "https://api.runware.ai/v1"

    def __init__(
        self,
        api_key: str | list[str] | None = None,
        config: ClientConfig | None = None,
    ):
        key = api_key if api_key is not None else os.environ.get("RUNWARE_API_KEY")
        if key is None:
            raise ValueError("api_key or RUNWARE_API_KEY is required")
        super().__init__("runware", key, config)

    def submit(
        self,
        model: str,
        prompt: str | None = None,
        image: str | os.PathLike[str] | None = None,
        video: str | os.PathLike[str] | None = None,
        workflow: str | None = None,
        **kwargs: Any,
    ) -> Response:
        record = self.resources.stats.start("submit")
        api_key = self._key_for_request()
        task = self._payload(model, prompt, image, video, workflow, kwargs)
        task["deliveryMethod"] = "sync"
        request_id = str(task["taskUUID"])
        _, response = self._request(
            [task],
            record.correlation_id,
            operation="submit",
            api_key=api_key,
        )
        status = self._status(response)
        self.resources.stats.update(record.correlation_id, request_id=request_id, status=status)
        if status in {"completed", "failed"}:
            self.resources.stats.update(record.correlation_id, finish=True)
            return self._normalize(response, record.correlation_id, request_id, task)
        return self._poll(request_id, record.correlation_id, api_key, task)

    def submit_async(
        self,
        model: str,
        webhook: str,
        prompt: str | None = None,
        image: str | os.PathLike[str] | None = None,
        video: str | os.PathLike[str] | None = None,
        workflow: str | None = None,
        **kwargs: Any,
    ) -> Response:
        if not webhook:
            raise ValueError("webhook is required")
        record = self.resources.stats.start("submit_async")
        api_key = self._key_for_request()
        task = self._payload(model, prompt, image, video, workflow, kwargs)
        task["deliveryMethod"] = "async"
        task["webhookURL"] = webhook
        request_id = str(task["taskUUID"])
        _, response = self._request(
            [task],
            record.correlation_id,
            operation="submit_async",
            api_key=api_key,
        )
        status = self._status(response)
        self.resources.stats.update(
            record.correlation_id,
            request_id=request_id,
            status=status,
            finish=status in {"completed", "failed"},
        )
        return self._normalize(response, record.correlation_id, request_id, task)

    def status(self, request_id: str) -> Response:
        record = self.resources.stats.find_by_request_id(request_id)
        if record is None:
            record = self.resources.stats.start("status")
            self.resources.stats.update(record.correlation_id, request_id=request_id)
        response = self._get_response(request_id, record.correlation_id, self._key_for_request())
        status = self._status(response)
        self.resources.stats.update(
            record.correlation_id,
            status=status,
            finish=status in {"completed", "failed"},
        )
        return self._normalize(response, record.correlation_id, request_id)

    def cancel(self, request_id: str) -> Response:
        del request_id
        raise CapabilityError("Runware task cancellation is not documented")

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
                raise TimeoutError(f"Runware task {request_id} polling timed out")
            response = self._get_response(request_id, correlation_id, api_key)
            status = self._status(response)
            terminal = status in {"completed", "failed"}
            self.resources.stats.update(correlation_id, status=status, finish=terminal)
            if terminal:
                return self._normalize(response, correlation_id, request_id, raw_request)
            if self.config.poll_interval > 0:
                time.sleep(min(self.config.poll_interval, max(0, deadline - time.monotonic())))

    def _get_response(self, request_id: str, correlation_id: str, api_key: str) -> Any:
        return self._request(
            [{"taskType": "getResponse", "taskUUID": request_id}],
            correlation_id,
            operation="status",
            api_key=api_key,
        )[1]

    def _request(
        self,
        tasks: list[dict[str, Any]],
        correlation_id: str,
        *,
        operation: str,
        api_key: str,
    ) -> tuple[int, Any]:
        return self.request_json(
            "POST",
            self.base_url,
            body=tasks,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
                "X-Correlation-ID": correlation_id,
            },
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
        selected_workflow, task_type = self._select_workflow(model, image, video, workflow, kwargs)
        positive_prompt = prompt if prompt is not None else kwargs.get("positivePrompt")
        if not isinstance(positive_prompt, str) or not positive_prompt.strip():
            raise ValueError("prompt is required")

        task = dict(kwargs)
        inputs = task.pop("inputs", {})
        reference_images = task.pop("reference_images", [])
        task.update(
            {
                "taskType": task_type,
                "taskUUID": str(uuid4()),
                "model": model,
                "positivePrompt": positive_prompt,
            }
        )
        inputs = self._prepare_inputs(
            inputs,
            model,
            image,
            video,
            selected_workflow,
            task_type,
            reference_images,
        )
        if inputs:
            task["inputs"] = inputs
        return task

    @staticmethod
    def _select_workflow(
        model: str,
        image: str | os.PathLike[str] | None,
        video: str | os.PathLike[str] | None,
        workflow: str | None,
        kwargs: dict[str, Any],
    ) -> tuple[str, str]:
        reference_to_video = workflow in {"r2v", "reference-to-video"}
        if reference_to_video:
            if video is not None:
                raise CapabilityError("reference-to-video accepts reference images, not a video input")
            selected_workflow = "reference-to-video"
        else:
            selected_workflow = validate_workflow_inputs(model, image, video, workflow)
        task_type = (
            "videoInference"
            if selected_workflow in {"text-to-video", "image-to-video", "video-to-video", "reference-to-video"}
            else "imageInference"
        )
        if selected_workflow == "raw":
            task_type = str(kwargs.get("taskType", ""))
            if task_type not in {"imageInference", "videoInference"}:
                raise ValueError("raw workflow requires taskType='imageInference' or 'videoInference'")
        return selected_workflow, task_type

    def _prepare_inputs(
        self,
        inputs: Any,
        model: str,
        image: str | os.PathLike[str] | None,
        video: str | os.PathLike[str] | None,
        workflow: str,
        task_type: str,
        reference_images: Any,
    ) -> dict[str, Any]:
        if not isinstance(inputs, dict):
            raise ValueError("inputs must be an object")
        if not isinstance(reference_images, (list, tuple)):
            raise ValueError("reference_images must be a list of images")
        if workflow == "reference-to-video":
            self._add_reference_images(inputs, image, reference_images)
        elif reference_images:
            raise ValueError("reference_images is only supported for reference-to-video")
        if image is not None and workflow != "reference-to-video":
            self._add_image(inputs, model, image, task_type)
        if video is not None:
            self._add_video(inputs, video)
        return inputs

    def _add_reference_images(
        self,
        inputs: dict[str, Any],
        image: str | os.PathLike[str] | None,
        reference_images: list[Any] | tuple[Any, ...],
    ) -> None:
        references = list(reference_images)
        if image is not None:
            references.insert(0, image)
        if references and "referenceImages" in inputs:
            raise ValueError("pass reference_images or inputs.referenceImages, not both")
        if not references:
            if not inputs.get("referenceImages"):
                raise CapabilityError("reference-to-video requires at least one reference image")
            return
        prepared_references = []
        for reference in references:
            media = self.prepare_media(reference)
            if media is None:
                raise ProviderError("Runware reference image could not be prepared")
            prepared_references.append(media)
        inputs["referenceImages"] = prepared_references

    def _add_image(
        self,
        inputs: dict[str, Any],
        model: str,
        image: str | os.PathLike[str],
        task_type: str,
    ) -> None:
        if task_type == "imageInference":
            input_name = "referenceImages" if model == "krea:krea@2-turbo" else "seedImage"
        else:
            input_name = "frameImages"
        if input_name in inputs:
            raise ValueError(f"pass image or inputs.{input_name}, not both")
        media = self.prepare_media(image)
        if media is None:
            raise ProviderError("Runware image input could not be prepared")
        inputs[input_name] = media if input_name == "seedImage" else [media]

    def _add_video(self, inputs: dict[str, Any], video: str | os.PathLike[str]) -> None:
        if "referenceVideos" in inputs:
            raise ValueError("pass video or inputs.referenceVideos, not both")
        media = self.prepare_media(video)
        if media is None:
            raise ProviderError("Runware video input could not be prepared")
        inputs["referenceVideos"] = [media]

    @staticmethod
    def _entries(response: Any) -> list[dict[str, Any]]:
        if not isinstance(response, dict):
            raise ProviderError("Runware response was not a JSON object")
        errors = response.get("errors")
        if isinstance(errors, list) and errors:
            return []
        data = response.get("data")
        if not isinstance(data, list) or not data or not all(isinstance(item, dict) for item in data):
            raise ProviderError("Runware response omitted a valid data array")
        return data

    @classmethod
    def _status(cls, response: Any) -> str:
        if not isinstance(response, dict):
            raise ProviderError("Runware response was not a JSON object")
        errors = response.get("errors")
        if isinstance(errors, list) and errors:
            return "failed"
        entries = cls._entries(response)
        statuses = {str(item.get("status", "")).lower() for item in entries}
        if statuses & {"error", "failed", "nsfw"}:
            return "failed"
        if statuses & {"processing", "queued", "pending"}:
            return "processing"
        if statuses and statuses <= {"success", "completed"}:
            return "completed"
        if any(item.get("imageURL") or item.get("videoURL") for item in entries):
            return "completed"
        raise ProviderError("Runware response did not include a recognized task status or output")

    @classmethod
    def _normalize(
        cls,
        response: Any,
        correlation_id: str,
        request_id: str,
        raw_request: Any = None,
    ) -> Response:
        status = cls._status(response)
        entries = response.get("data", []) if isinstance(response, dict) else []
        urls = extract_media_urls(entries) if status == "completed" else []
        media_url = urls[0] if len(urls) == 1 else urls or None
        errors = response.get("errors", []) if isinstance(response, dict) else []
        messages = [
            str(error.get("message") or error.get("code") or error)
            for error in errors
            if isinstance(error, dict)
        ]
        if not messages and status == "failed":
            messages = [
                str(item.get("error", {}).get("message") or item.get("error"))
                for item in entries
                if isinstance(item.get("error"), dict) or item.get("error")
            ]
        return Response(
            request_id=request_id,
            correlation_id=correlation_id,
            status=status,
            result=entries if status == "completed" else None,
            error="; ".join(messages) if messages else None,
            raw_request=raw_request,
            raw_response=response,
            media_url=media_url,
        )
