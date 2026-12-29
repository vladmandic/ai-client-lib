"""VidLab image and video generation adapter.

Endpoints (https://docs.vidlab.ai/, verified 2026-12-28), all under
`https://vidlab.ai/v1`:

    upload           POST /uploads                  raw bytes -> data.url
    submit           POST /generations              {model, input, webhook_url?}
    status           GET  /generations/{id}?wait=N (0-60 s long poll)

Reference media: every video model reads the same input fields. `images`
holds reference images (cited as `@Image 1`..`@Image N` in the prompt),
`image_mode` picks how images are read (omitted: 1 image alone is the first
frame, more images - or any video/audio - are references; "reference" forces
references, "first_frame" locks images[0] as the opening frame), `videos` and
`audios` hold reference clips and sounds (`@Video 1`, `@Audio 1`), and
`end_image` the closing frame where the model takes one. Local files are
uploaded through POST /uploads first; https URLs and base64 data URLs pass
through unchanged. `video` (the submit argument) and the `videos` kwarg are
both reference clips.

MODEL_LIMITS records the input params of the models this app renders with
(reference caps and the resolution/aspect_ratio/duration/generate_audio/
end_image options each takes); every one of them is validated locally so a
mismatch raises CapabilityError before the call instead of VidLab's
400 invalid_input.
"""

# Provider adapters intentionally keep parallel lifecycle methods.
# pylint: disable=duplicate-code

from __future__ import annotations

import logging
import mimetypes
import os
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote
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

log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class ModelCaps:
    """Input params of one VidLab model (GET /v1/models/{id}, 2026-12-29)."""

    max_images: int
    max_videos: int
    max_audios: int
    image_mode: bool  # the model accepts the input.image_mode field
    resolutions: tuple[str, ...]
    aspect_ratios: tuple[str, ...]
    duration_min: int
    duration_max: int
    generate_audio: bool  # the model accepts the input.generate_audio field
    end_image: bool  # the model accepts the input.end_image field


_RATIO_6 = ("16:9", "9:16", "1:1", "4:3", "3:4", "21:9")
_RATIO_6_ADAPTIVE = (*_RATIO_6, "adaptive")
_RATIO_5 = ("16:9", "9:16", "1:1", "4:3", "3:4")

# Reference-capable video models this app renders with (docs.vidlab.ai model
# pages, cross-checked against GET /v1/models/{id}). Models not listed keep
# the legacy behaviour: image lists pass through and image_mode is sent for
# reference-to-video unless the model name contains "magi" (which refuses it).
# max_audios == 0 marks models with no audio-reference fields (kling-4.0):
# audio refs are dropped with a log line. max_videos == 1 marks models whose
# wire schema takes only the singular `video` field (no `videos` array).
MODEL_LIMITS: dict[str, ModelCaps] = {
    "kling-4.0": ModelCaps(10, 1, 0, True, ("720p", "1080p"), ("16:9", "9:16", "1:1"), 3, 30, False, False),
    "magi-2": ModelCaps(10, 5, 5, False, ("1080p",), _RATIO_6, 4, 30, True, False),
    "muse-video-2": ModelCaps(20, 5, 5, True, ("720p",), _RATIO_6, 4, 30, False, False),
    "muse-video-2-enhanced": ModelCaps(10, 5, 5, True, ("1080p",), _RATIO_5, 4, 30, False, False),
    "pixverse-v7": ModelCaps(30, 5, 5, True, ("480p", "720p", "1080p", "2k"), (*_RATIO_6_ADAPTIVE, "3:2", "2:3"), 3, 60, True, False),
    "seedance-2.6": ModelCaps(30, 10, 10, True, ("720p", "1080p", "4k"), _RATIO_6_ADAPTIVE, 4, 30, True, True),
    "seedance-2.6-flash": ModelCaps(10, 5, 5, True, ("720p", "1080p"), _RATIO_6_ADAPTIVE, 4, 30, True, True),
    "wan-4-prime": ModelCaps(50, 10, 10, True, ("480p", "720p", "1080p"), _RATIO_6_ADAPTIVE, 2, 45, True, True),
    "wan-4-preview": ModelCaps(50, 10, 10, True, ("480p", "720p", "1080p"), _RATIO_6_ADAPTIVE, 2, 45, True, True),
}


class Vidlab(ProviderHttpClient):
    """Client for VidLab's unified generations API."""

    base_url = "https://vidlab.ai/v1"

    def __init__(
        self,
        api_key: str | list[str] | None = None,
        config: ClientConfig | None = None,
    ):
        key = api_key if api_key is not None else os.environ.get("VIDLAB_API_KEY")
        if key is None:
            raise ValueError("api_key or VIDLAB_API_KEY is required")
        super().__init__("vidlab", key, config)

    def submit(
        self,
        model: str,
        prompt: str | None = None,
        image: str | os.PathLike[str] | list[str | os.PathLike[str]] | None = None,
        video: str | os.PathLike[str] | None = None,
        workflow: str | None = None,
        *,
        headers: dict[str, str] | None = None,
        idempotency_key: str | None = None,
        **kwargs: Any,
    ) -> Response:
        record = self.resources.stats.start("submit")
        try:
            api_key = self._key_for_request()
            body = self._payload(
                model,
                prompt,
                image,
                video,
                workflow,
                kwargs,
                record.correlation_id,
                api_key,
            )
            key = idempotency_key or str(uuid4())
            _, response = self._request(
                "POST",
                "/generations",
                record.correlation_id,
                operation="submit",
                body=body,
                api_key=api_key,
                headers=headers,
                idempotency_key=key,
            )
            generation_id = self._generation_id(response)
            status = self._status(response)
            self.resources.stats.update(record.correlation_id, request_id=generation_id, status=status)
            return self._poll(
                generation_id,
                record.correlation_id,
                api_key,
                raw_request=body,
                headers=headers,
            )
        except Exception as exc:  # pylint: disable=broad-exception-caught  # the record must not stay open
            self.resources.stats.update(record.correlation_id, status="failed", error=str(exc) or type(exc).__name__, finish=True)
            raise

    def submit_async(
        self,
        model: str,
        webhook: str,
        prompt: str | None = None,
        image: str | os.PathLike[str] | list[str | os.PathLike[str]] | None = None,
        video: str | os.PathLike[str] | None = None,
        workflow: str | None = None,
        *,
        headers: dict[str, str] | None = None,
        idempotency_key: str | None = None,
        **kwargs: Any,
    ) -> Response:
        if not webhook:
            raise ValueError("webhook is required")
        record = self.resources.stats.start("submit_async")
        try:
            api_key = self._key_for_request()
            body = self._payload(
                model,
                prompt,
                image,
                video,
                workflow,
                kwargs,
                record.correlation_id,
                api_key,
            )
            body["webhook_url"] = webhook
            key = idempotency_key or str(uuid4())
            _, response = self._request(
                "POST",
                "/generations",
                record.correlation_id,
                operation="submit_async",
                body=body,
                api_key=api_key,
                headers=headers,
                idempotency_key=key,
            )
            generation_id = self._generation_id(response)
            status = self._status(response)
            self.resources.stats.update(
                record.correlation_id,
                request_id=generation_id,
                status=status,
                finish=status in {"completed", "failed"},
            )
            return self._normalize(response, record.correlation_id, status, generation_id, body)
        except Exception as exc:  # pylint: disable=broad-exception-caught  # the record must not stay open
            self.resources.stats.update(record.correlation_id, status="failed", error=str(exc) or type(exc).__name__, finish=True)
            raise

    def status(self, request_id: str, *, wait: int = 0) -> Response:
        if not 0 <= wait <= 60:
            raise ValueError("wait must be between 0 and 60 seconds")
        record = self.resources.stats.find_by_request_id(request_id)
        if record is None:
            record = self.resources.stats.start("status")
            self.resources.stats.update(record.correlation_id, request_id=request_id)
        response = self._get_generation(request_id, record.correlation_id, wait, self._key_for_request())
        status = self._status(response)
        self.resources.stats.update(
            record.correlation_id,
            status=status,
            finish=status in {"completed", "failed"},
        )
        return self._normalize(response, record.correlation_id, status, request_id)

    def cancel(self, request_id: str) -> Response:
        del request_id
        raise CapabilityError("VidLab generation cancellation is not documented")

    def _poll(
        self,
        request_id: str,
        correlation_id: str,
        api_key: str,
        *,
        raw_request: Any = None,
        headers: dict[str, str] | None = None,
    ) -> Response:
        deadline = time.monotonic() + self.config.poll_timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                self.resources.stats.update(correlation_id, status="failed", error="polling timeout", finish=True)
                raise TimeoutError(f"VidLab generation {request_id} polling timed out")
            wait = min(60, int(remaining))
            response = self._get_generation(request_id, correlation_id, wait, api_key, headers)
            status = self._status(response)
            self.resources.stats.update(correlation_id, status=status)
            if status in {"completed", "failed"}:
                self.resources.stats.update(correlation_id, status=status, finish=True)
                return self._normalize(response, correlation_id, status, request_id, raw_request)
            if self.config.poll_interval > 0:
                time.sleep(min(self.config.poll_interval, max(0, deadline - time.monotonic())))

    def _get_generation(
        self,
        request_id: str,
        correlation_id: str,
        wait: int,
        api_key: str,
        headers: dict[str, str] | None = None,
    ) -> Any:
        query = f"?wait={wait}" if wait else ""
        _, response = self._request(
            "GET",
            f"/generations/{quote(request_id, safe='')}{query}",
            correlation_id,
            operation="status",
            api_key=api_key,
            headers=headers,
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
        headers: dict[str, str] | None = None,
        idempotency_key: str | None = None,
    ) -> tuple[int, Any]:
        request_headers = dict(headers or {})
        request_headers.update(
            {
                "Authorization": f"Bearer {api_key or self._key_for_request()}",
                "Content-Type": "application/json",
                "X-Correlation-ID": correlation_id,
            }
        )
        if idempotency_key is not None:
            request_headers["Idempotency-Key"] = idempotency_key
        return self.request_json(
            method,
            f"{self.base_url}{path}",
            body=body,
            headers=request_headers,
            correlation_id=correlation_id,
            operation=operation,
        )

    def _payload(
        self,
        model: str,
        prompt: str | None,
        image: str | os.PathLike[str] | list[str | os.PathLike[str]] | None,
        video: str | os.PathLike[str] | None,
        workflow: str | None,
        kwargs: dict[str, Any],
        correlation_id: str,
        api_key: str,
    ) -> dict[str, Any]:
        references = image if isinstance(image, list) else [image] if image is not None else []
        # `images` kwarg feeds the same reference pipeline as `videos`/`audios` (merge, never drop)
        if kwargs.get("images") is not None:
            if not isinstance(kwargs["images"], list):
                raise ValueError("images must be a list of https URLs, data URLs or local paths")
            references = [*references, *kwargs["images"]]
        # `video` is a reference clip on the reference-capable models, not a
        # video-to-video source: validate against the image inputs alone.
        selected_workflow = validate_workflow_inputs(model, references[0] if references else None, None, workflow)
        if selected_workflow == "video-to-video":
            raise CapabilityError("VidLab video-to-video is not documented; use `video`/`videos` as a reference clip")
        if not prompt:
            raise ValueError("prompt is required")
        input_data = dict(kwargs)
        input_data.pop("images", None)
        # billing caps are body-level, not input fields; pop them first
        max_cost, max_wait = self._pop_billing_caps(input_data)
        input_data["prompt"] = prompt

        clip_refs: list[str | os.PathLike[str]] = self._reference_clips(video, input_data)
        audio_refs = input_data.pop("audios", None) or []
        if not isinstance(audio_refs, list):
            raise ValueError("audios must be a list of https URLs, data URLs or local paths")
        end_image = input_data.pop("end_image", None)

        limits = MODEL_LIMITS.get(model.lower())
        if limits is not None:
            if audio_refs and limits.max_audios == 0:
                # no audio-reference fields (kling-4.0); the song is re-muxed
                # downstream anyway, so dropping preserves the outcome
                log.info("model %s takes no audios; dropping %d reference audio(s)", model, len(audio_refs))
                audio_refs = []
            self._validate_reference_counts(model, limits, references, clip_refs, audio_refs)
            self._validate_params(model, limits, input_data, end_image)

        self._apply_image_mode(input_data, model, selected_workflow, limits, references, clip_refs, audio_refs)

        if references:
            input_data["images"] = [self._prepare_file(reference, correlation_id, api_key) for reference in references]
        if clip_refs:
            prepared = [self._prepare_file(clip, correlation_id, api_key) for clip in clip_refs]
            if limits is not None and limits.max_videos == 1:
                # single-clip models take the singular `video` field, no `videos` array
                input_data["video"] = prepared[0]
            else:
                input_data["videos"] = prepared
        if audio_refs:
            input_data["audios"] = [self._prepare_file(audio, correlation_id, api_key) for audio in audio_refs]
        if end_image is not None:
            input_data["end_image"] = self._prepare_file(end_image, correlation_id, api_key)
        body: dict[str, Any] = {"model": model, "input": input_data}
        if max_cost is not None:
            body["max_cost_usd"] = max_cost
        if max_wait is not None:
            body["max_wait_s"] = max_wait
        return body

    @staticmethod
    def _pop_billing_caps(input_data: dict[str, Any]) -> tuple[Any, Any]:
        """Pop the body-level max_cost_usd / max_wait_s fields."""
        max_cost = input_data.pop("max_cost_usd", None)
        max_wait = input_data.pop("max_wait_s", None)
        return max_cost, max_wait

    @staticmethod
    def _apply_image_mode(
        input_data: dict[str, Any],
        model: str,
        selected_workflow: str,
        limits: ModelCaps | None,
        references: list[Any],
        clip_refs: list[Any],
        audio_refs: list[Any],
    ) -> None:
        """Validate an explicit image_mode, or set "reference" for r2v."""
        accepts_image_mode = limits.image_mode if limits is not None else "magi" not in model.lower()
        mode = input_data.pop("image_mode", None)
        if mode is None:
            if selected_workflow == "reference-to-video" and accepts_image_mode:
                input_data["image_mode"] = "reference"
            return
        mode = str(mode).lower()
        if mode not in {"first_frame", "reference"}:
            raise CapabilityError(f"image_mode must be 'first_frame' or 'reference' (got {mode!r})")
        if not accepts_image_mode:
            raise CapabilityError(f"VidLab model {model!r} does not accept image_mode")
        if mode == "first_frame" and (len(references) > 1 or clip_refs or audio_refs):
            raise CapabilityError("image_mode 'first_frame' cannot be combined with extra images, videos or audios")
        input_data["image_mode"] = mode

    @staticmethod
    def _reference_clips(video: str | os.PathLike[str] | None, input_data: dict[str, Any]) -> list[str | os.PathLike[str]]:
        """Reference clips: the `video` submit argument first, then `videos`."""
        clip_refs: list[str | os.PathLike[str]] = []
        if video is not None:
            clip_refs.append(video)
        extra_clips = input_data.pop("videos", None)
        if extra_clips is not None:
            if not isinstance(extra_clips, list):
                raise ValueError("videos must be a list of https URLs, data URLs or local paths")
            clip_refs.extend(extra_clips)
        return clip_refs

    @staticmethod
    def _validate_params(model: str, limits: ModelCaps, input_data: dict[str, Any], end_image: Any) -> None:
        """Refuse the option/value combos VidLab would answer 400 invalid_input for."""
        if end_image is not None and not limits.end_image:
            raise CapabilityError(f"VidLab model {model!r} takes no end_image")
        if "generate_audio" in input_data:
            if not limits.generate_audio:
                # the model generates sound anyway (muse models, kling-4.0),
                # so dropping the field preserves the call's outcome
                log.info("model %s takes no generate_audio; dropping it", model)
                del input_data["generate_audio"]
            elif not isinstance(input_data["generate_audio"], bool):
                raise CapabilityError(f"VidLab model {model!r} generate_audio must be true or false (got {input_data['generate_audio']!r})")
        resolution = input_data.get("resolution")
        if resolution is not None and str(resolution).lower() not in limits.resolutions:
            raise CapabilityError(f"VidLab model {model!r} resolution must be one of {', '.join(limits.resolutions)} (got {resolution!r})")
        aspect_ratio = input_data.get("aspect_ratio")
        if aspect_ratio is not None and str(aspect_ratio) not in limits.aspect_ratios:
            raise CapabilityError(f"VidLab model {model!r} aspect_ratio must be one of {', '.join(limits.aspect_ratios)} (got {aspect_ratio!r})")
        duration = input_data.get("duration")
        if duration is not None:
            if not isinstance(duration, int | float) or isinstance(duration, bool):
                raise CapabilityError(f"VidLab model {model!r} duration must be a number of seconds (got {duration!r})")
            if not limits.duration_min <= duration <= limits.duration_max:
                raise CapabilityError(f"VidLab model {model!r} duration must be between {limits.duration_min} and {limits.duration_max} seconds (got {duration})")

    @staticmethod
    def _validate_reference_counts(
        model: str,
        limits: ModelCaps,
        images: list[Any],
        videos: list[Any],
        audios: list[Any],
    ) -> None:
        for kind, count, maximum in (
            ("images", len(images), limits.max_images),
            ("videos", len(videos), limits.max_videos),
            ("audios", len(audios), limits.max_audios),
        ):
            if count > maximum:
                raise CapabilityError(f"VidLab model {model!r} takes at most {maximum} reference {kind} (got {count})")

    def _prepare_file(
        self,
        media: str | os.PathLike[str],
        correlation_id: str,
        api_key: str,
    ) -> str:
        """Resolve one reference file to a VidLab URL.

        https URLs and base64 data URLs pass through; local files are uploaded
        to POST /uploads (raw bytes + guessed media type) and the returned
        data.url is used in the generation request.
        """
        value = os.fspath(media)
        if value.startswith(("http://", "https://", "data:")):
            return value
        file_name = os.path.basename(value)
        content_type = mimetypes.guess_type(file_name)[0] or "application/octet-stream"
        with open(value, "rb") as media_file:
            data = media_file.read()
        self.resources.acquire()
        self.resources.stats.begin_http()
        try:
            self.resources.rate_limit(self.config.requests_per_second)
            response = self.resources.pool.request(
                "POST",
                f"{self.base_url}/uploads",
                body=data,
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": content_type,
                    "X-File-Name": file_name,
                    "X-Correlation-ID": correlation_id,
                },
                preload_content=True,
            )
            self.resources.stats.record_attempt(correlation_id, response.status)
        except urllib3.exceptions.HTTPError as error:
            raise ProviderError("VidLab upload request failed") from error
        finally:
            self.resources.stats.end_http()
            self.resources.release()
        result = self._decode(response)
        if response.status >= 400:
            raise HttpProviderError(response.status, self._error_message(result), raw_response=result)
        try:
            return str(result["data"]["url"])
        except (KeyError, TypeError) as error:
            raise ProviderError("VidLab upload response did not include data.url") from error

    @staticmethod
    def _generation_id(response: Any) -> str:
        try:
            return str(response["data"]["id"])
        except (KeyError, TypeError) as error:
            raise ProviderError("VidLab response did not include a generation id") from error

    @staticmethod
    def _generation(response: Any) -> dict[str, Any]:
        if not isinstance(response, dict) or not isinstance(response.get("data"), dict):
            return {}
        return response["data"]

    @classmethod
    def _status(cls, response: Any) -> str:
        value = str(cls._generation(response).get("status", "")).lower()
        return {
            "queued": "queued",
            "running": "processing",
            "succeeded": "completed",
            "failed": "failed",
        }.get(value, "processing")

    @classmethod
    def _normalize(
        cls,
        response: Any,
        correlation_id: str,
        status: str,
        request_id: str,
        raw_request: Any = None,
    ) -> Response:
        generation = cls._generation(response)
        error = generation.get("error")
        if isinstance(error, dict):
            error = error.get("message") or error.get("code") or str(error)
        result = generation if status == "completed" else None
        urls = extract_media_urls(generation.get("outputs")) if status == "completed" else []
        media_url = urls[0] if len(urls) == 1 else urls or None
        return Response(
            request_id=request_id,
            status=status,
            result=result,
            error=str(error) if error else None,
            raw_response=response,
            correlation_id=correlation_id,
            raw_request=raw_request,
            media_url=media_url,
        )
