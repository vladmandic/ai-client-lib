"""KIE Market API adapter for verified example models."""

# Provider adapters intentionally keep parallel lifecycle methods.
# pylint: disable=duplicate-code

from __future__ import annotations

import json
import mimetypes
import os
import re
import time
from typing import Any
from urllib.parse import urlencode

from urllib3.filepost import encode_multipart_formdata

from .core import (
    CapabilityError,
    ClientConfig,
    HttpProviderError,
    ProviderHttpClient,
    Response,
    extract_media_urls,
    validate_workflow_inputs,
)


class Kie(ProviderHttpClient):
    """Client for the verified KIE Seedream and Kling Market models."""

    base_url = "https://api.kie.ai"
    upload_url = "https://kieai.redpandaai.co/api/file-stream-upload"

    def __init__(
        self,
        api_key: str | list[str] | None = None,
        config: ClientConfig | None = None,
    ):
        key = api_key if api_key is not None else os.environ.get("KIE_API_KEY")
        if key is None:
            raise ValueError("api_key or KIE_API_KEY is required")
        super().__init__("kie", key, config)

    def submit(
        self,
        model: str,
        prompt: str,
        image: str | os.PathLike[str] | list[str | os.PathLike[str]] | None = None,
        video: str | os.PathLike[str] | None = None,
        workflow: str | None = None,
        **kwargs: Any,
    ) -> Response:
        record = self.resources.stats.start("submit")
        api_key = self._key_for_request()
        prepared_image, prepared_video = self._prepare_media(image, video, record.correlation_id, api_key)
        self._normalize_resolution(model, kwargs)
        body = self._body(model, prompt, prepared_image, prepared_video, workflow, kwargs)
        response = self._request("POST", "/api/v1/jobs/createTask", record.correlation_id, body, api_key, operation="submit")
        task_id = self._task_id(response)
        if task_id is None:
            error_msg = self._extract_error(response)
            self.resources.stats.update(
                record.correlation_id,
                status="failed",
                error=error_msg,
                finish=True,
            )
            return self._normalize(
                response,
                record.correlation_id,
                "failed",
                "",
                raw_request=body,
            )
        self.resources.stats.update(record.correlation_id, request_id=task_id, status="queued")
        return self._poll(task_id, record.correlation_id, api_key, raw_request=body)

    def submit_async(
        self,
        model: str,
        webhook: str,
        prompt: str,
        image: str | os.PathLike[str] | list[str | os.PathLike[str]] | None = None,
        video: str | os.PathLike[str] | None = None,
        workflow: str | None = None,
        **kwargs: Any,
    ) -> Response:
        record = self.resources.stats.start("submit_async")
        api_key = self._key_for_request()
        prepared_image, prepared_video = self._prepare_media(image, video, record.correlation_id, api_key)
        self._normalize_resolution(model, kwargs)
        body = self._body(model, prompt, prepared_image, prepared_video, workflow, kwargs)
        body["callBackUrl"] = webhook
        response = self._request("POST", "/api/v1/jobs/createTask", record.correlation_id, body, api_key, operation="submit_async")
        task_id = self._task_id(response)
        if task_id is None:
            error_msg = self._extract_error(response)
            self.resources.stats.update(
                record.correlation_id,
                status="failed",
                error=error_msg,
                finish=True,
            )
            return self._normalize(
                response,
                record.correlation_id,
                "failed",
                "",
                raw_request=body,
            )
        self.resources.stats.update(record.correlation_id, request_id=task_id, status="queued")
        return self._normalize(
            response,
            record.correlation_id,
            "queued",
            task_id,
            raw_request=body,
        )

    def status(self, request_id: str) -> Response:
        record = self.resources.stats.find_by_request_id(request_id)
        if record is None:
            record = self.resources.stats.start("status")
            self.resources.stats.update(record.correlation_id, request_id=request_id)
        response = self._request(
            "GET",
            f"/api/v1/jobs/recordInfo?{urlencode({'taskId': request_id})}",
            record.correlation_id,
            api_key=self._key_for_request(),
            operation="status",
        )
        status = self._status(response)
        self.resources.stats.update(
            record.correlation_id,
            status=status,
            finish=status in {"completed", "failed"},
        )
        return self._normalize(response, record.correlation_id, status, request_id)

    def cancel(self, request_id: str) -> Response:
        del request_id
        raise CapabilityError("KIE cancellation is not documented")

    def _poll(
        self,
        task_id: str,
        correlation_id: str,
        api_key: str,
        raw_request: Any = None,
    ) -> Response:
        deadline = time.monotonic() + self.config.poll_timeout
        while time.monotonic() < deadline:
            response = self._request(
                "GET",
                f"/api/v1/jobs/recordInfo?{urlencode({'taskId': task_id})}",
                correlation_id,
                api_key=api_key,
                operation="status",
            )
            status = self._status(response)
            self.resources.stats.update(correlation_id, status=status)
            if status in {"completed", "failed"}:
                self.resources.stats.update(correlation_id, status=status, finish=True)
                return self._normalize(
                    response,
                    correlation_id,
                    status,
                    task_id,
                    raw_request=raw_request,
                )
            time.sleep(self.config.poll_interval)
        self.resources.stats.update(correlation_id, error="polling timeout")
        raise TimeoutError(f"KIE task {task_id} polling timed out")

    def _request(
        self,
        method: str,
        path: str,
        correlation_id: str,
        body: dict[str, Any] | None = None,
        api_key: str | None = None,
        operation: str = "submit",
    ) -> Any:
        headers = {
            "Authorization": f"Bearer {api_key or self._key_for_request()}",
            "Content-Type": "application/json",
            "X-Correlation-ID": correlation_id,
        }
        _, response = self.request_json(
            method,
            f"{self.base_url}{path}",
            body=body,
            headers=headers,
            correlation_id=correlation_id,
            operation=operation,
        )
        return response

    def _prepare_media(
        self,
        image: str | os.PathLike[str] | list[str | os.PathLike[str]] | None,
        video: str | os.PathLike[str] | None,
        correlation_id: str,
        api_key: str,
    ) -> tuple[str | list[str] | None, str | None]:
        prepared_image: str | list[str] | None
        if isinstance(image, list):
            prepared_images: list[str] = []
            for reference in image:
                prepared = self._prepare_one_media(reference, correlation_id, api_key)
                if prepared is None:
                    raise ValueError("KIE image references cannot be None")
                prepared_images.append(prepared)
            prepared_image = prepared_images
        else:
            prepared_image = self._prepare_one_media(image, correlation_id, api_key)
        return (
            prepared_image,
            self._prepare_one_media(video, correlation_id, api_key),
        )

    def _prepare_one_media(
        self,
        media: str | os.PathLike[str] | None,
        correlation_id: str,
        api_key: str,
    ) -> str | None:
        if media is None:
            return None
        value = str(media)
        if value.startswith(("http://", "https://", "oss://")):
            return value
        return self._upload_file(value, correlation_id, api_key)

    def _upload_file(self, path: str, correlation_id: str, api_key: str) -> str:
        file_name = os.path.basename(path)
        with open(path, "rb") as media_file:
            fields = {
                "file": (file_name, media_file.read(), mimetypes.guess_type(path)[0] or "application/octet-stream"),
                "uploadPath": "media",
                "fileName": file_name,
            }
        body, content_type = encode_multipart_formdata(fields)
        self.resources.acquire()
        self.resources.stats.begin_http()
        try:
            response = self.resources.pool.request(
                "POST",
                self.upload_url,
                body=body,
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": content_type,
                    "X-Correlation-ID": correlation_id,
                },
            )
            if response.status >= 400:
                raise HttpProviderError(response.status, "KIE file upload failed")
            result = self._decode(response)
            try:
                data = result.get("data") if isinstance(result, dict) else None
                file_url = (
                    data.get("downloadUrl") or data.get("fileUrl") or data.get("url")
                    if isinstance(data, dict)
                    else None
                )
                if not file_url:
                    raise KeyError("downloadUrl/fileUrl")
                return str(file_url)
            except (KeyError, TypeError) as error:
                raise RuntimeError("KIE upload response did not include data.downloadUrl or data.fileUrl") from error
        finally:
            self.resources.stats.end_http()
            self.resources.release()

    @staticmethod
    def _normalize_resolution(model: str, kwargs: dict[str, Any]) -> None:
        """Spell resolutions the way each KIE model expects.

        Most KIE video models accept lowercase (`480p`/`720p`/`1080p`); Muse
        Video 2.0 is lowercase and `720p`-only, and Kling 4.5 Preview rejects
        uppercase with "resolution must be one of 480p, 1080p".
        """
        resolution = kwargs.get("resolution")
        if not isinstance(resolution, str):
            return
        normalized_model = re.sub(r"[^a-z0-9]+", "", model.lower())
        if "muse" in normalized_model or "kling45" in normalized_model:
            kwargs["resolution"] = resolution.lower()
        else:
            kwargs["resolution"] = resolution.upper()

    # KIE models that spell the output-aspect field ``ratio`` (all documented KIE
    # video models that use ``aspect_ratio`` are handled by renaming below).
    _RATIO_MODELS = ("kling", "muse")
    # Models whose aspect enum spells the auto value ``adaptive`` instead of ``auto``.
    _ADAPTIVE_MODELS = ("wan30", "happywan")

    @classmethod
    def _normalize_aspect_field(cls, model: str, input_data: dict[str, Any]) -> None:
        """Rename the aspect-ratio field to the spelling each model family accepts.

        Sending ``ratio`` to a model that expects ``aspect_ratio`` makes KIE reject
        the task with "unsupported field: ratio" (e.g. ``wan/3-0-video``,
        ``happywan/video``, ``seedream``, ``minimax``, ``pixverse``). ``ratio``
        stays only for the families that document it (``kling``, ``muse``); the
        ``auto`` value maps to ``adaptive`` where that is the enum spelling.
        """
        normalized_model = re.sub(r"[^a-z0-9]+", "", model.lower())
        ratio = input_data.pop("ratio", None)
        if ratio is None:
            return
        if any(family in normalized_model for family in cls._RATIO_MODELS):
            input_data["ratio"] = ratio
            return
        if any(family in normalized_model for family in cls._ADAPTIVE_MODELS):
            ratio = "adaptive" if ratio == "auto" else ratio
        input_data["aspect_ratio"] = ratio

    @classmethod
    def _body(
        cls,
        model: str,
        prompt: str,
        image: str | list[str] | None,
        video: str | None,
        workflow: str | None,
        kwargs: dict[str, Any],
    ) -> dict[str, Any]:
        references = image if isinstance(image, list) else [image] if image is not None else []
        validation_image = references[0] if references else None
        workflow = validate_workflow_inputs(model, validation_image, video, workflow)
        input_data = {"prompt": prompt, **kwargs}
        cls._normalize_aspect_field(model, input_data)
        if "seedream" in model.lower():
            input_data.setdefault("quality", "basic")
            input_data.setdefault("aspect_ratio", "1:1")
        if workflow in {"image-to-image", "image-to-video", "edit", "reference-to-video"}:
            image_urls = list(references)
            if any(not url.startswith(("http://", "https://", "oss://")) for url in image_urls):
                raise CapabilityError("KIE image workflows require a public image URL")
            normalized_model = re.sub(r"[^a-z0-9]+", "", model.lower())
            if "wan30" in normalized_model:
                input_data["reference_image_urls"] = image_urls
            elif "kling45" in normalized_model:
                input_data["first_frame_url"] = image_urls[0]
                if len(image_urls) == 2:
                    input_data["end_frame_url"] = image_urls[1]
            elif "muse" in normalized_model:
                if workflow == "image-to-video":
                    input_data["first_frame_url"] = image_urls[0]
                else:
                    input_data["reference_images"] = image_urls
            elif workflow == "reference-to-video":
                input_data["reference_image_urls"] = image_urls
            elif "banana" in model.lower() or "z-image" in model.lower():
                input_data["image_input"] = image_urls
            elif "minimax" in model.lower():
                if len(image_urls) > 2:
                    raise ValueError("KIE MiniMax video models accept at most two reference images")
                input_data["first_frame_url"] = image_urls[0]
                if len(image_urls) == 2:
                    input_data["last_frame_url"] = image_urls[1]
            else:
                input_data["image_urls"] = image_urls
        elif workflow == "video-to-video":
            video_url = str(video)
            if not video_url.startswith(("http://", "https://", "oss://")):
                raise CapabilityError("KIE video workflows require a public video URL")
            input_data["video_urls"] = [video_url]
        return {"model": model, "input": input_data}

    @staticmethod
    def _task_id(response: Any) -> str | None:
        if not isinstance(response, dict):
            return None
        data = response.get("data")
        if not isinstance(data, dict):
            return None
        task_id = data.get("taskId")
        return str(task_id) if task_id is not None else None

    @staticmethod
    def _extract_error(response: Any) -> str:
        if isinstance(response, dict):
            return str(
                response.get("msg")
                or response.get("message")
                or response.get("failMsg")
                or "KIE request failed"
            )
        return "KIE request failed"

    @staticmethod
    def _status(response: Any) -> str:
        try:
            state = str(response["data"]["state"]).lower()
        except (KeyError, TypeError):
            return "failed"
        return {
            "waiting": "queued",
            "queuing": "queued",
            "generating": "processing",
            "success": "completed",
            "fail": "failed",
        }.get(state, "processing")

    @classmethod
    def _extract_media_url(cls, result: Any, data: Any) -> str | list[str] | None:
        urls: list[str] = []
        if isinstance(result, dict):
            urls.extend(extract_media_urls(result.get("resultUrls")))
            urls.extend(extract_media_urls(result.get("resultUrl")))
            urls.extend(extract_media_urls(result.get("fileUrl")))
            urls.extend(extract_media_urls(result.get("downloadUrl")))
        if not urls and isinstance(data, dict):
            resp = data.get("response")
            if isinstance(resp, dict):
                urls.extend(extract_media_urls(resp.get("resultUrls")))
                urls.extend(extract_media_urls(resp.get("resultUrl")))
                urls.extend(extract_media_urls(resp.get("fileUrl")))
                urls.extend(extract_media_urls(resp.get("downloadUrl")))
            urls.extend(extract_media_urls(data.get("resultUrls")))
            urls.extend(extract_media_urls(data.get("downloadUrl")))
            urls.extend(extract_media_urls(data.get("fileUrl")))
        if not urls and result is not None:
            urls = extract_media_urls(result)
        if not urls:
            return None
        return urls[0] if len(urls) == 1 else urls

    @classmethod
    def _normalize(
        cls,
        response: Any,
        correlation_id: str,
        status: str,
        request_id: str,
        raw_request: Any = None,
    ) -> Response:
        data = response.get("data") if isinstance(response, dict) else {}
        if not isinstance(data, dict):
            data = {}
        result = None
        error = response.get("msg") or response.get("message") if isinstance(response, dict) else None
        if status == "completed":
            result_json = data.get("resultJson")
            try:
                result = json.loads(result_json) if isinstance(result_json, str) else result_json
            except json.JSONDecodeError:
                result = result_json
        elif status == "failed":
            error = data.get("failMsg") or error
        media_url = cls._extract_media_url(result, data) if status == "completed" else None
        return Response(
            request_id=request_id if request_id else None,
            status=status,
            result=result,
            error=str(error) if error else None,
            fail_code=str(data.get("failCode")) if data.get("failCode") is not None else None,
            task_params=_decode_task_params(data),
            raw_response=response,
            correlation_id=correlation_id,
            raw_request=raw_request,
            media_url=media_url,
        )


def _decode_task_params(data: dict[str, Any]) -> Any:
    """Best-effort decode of the provider-echoed task parameters."""
    if not isinstance(data, dict):
        return None
    params = data.get("param") or data.get("paramJson")
    if params is None:
        return None
    if not isinstance(params, str):
        return params
    try:
        decoded = json.loads(params)
    except (json.JSONDecodeError, TypeError):
        return params
    if isinstance(decoded, dict) and isinstance(decoded.get("input"), str):
        try:
            decoded["input"] = json.loads(decoded["input"])
        except (json.JSONDecodeError, TypeError):
            pass
    return decoded
