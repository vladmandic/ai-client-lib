"""Common helper functions for test scripts."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import TYPE_CHECKING, Any

from cli.core import ProviderError
from srv.logger import log

if TYPE_CHECKING:
    import os


def parse_kwargs(raw: str | None) -> dict[str, Any]:
    """Parse a JSON string of additional keyword arguments."""
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as err:
        raise argparse.ArgumentTypeError(f"Invalid JSON string for --kwargs: {err}") from err
    if not isinstance(parsed, dict):
        raise argparse.ArgumentTypeError(f"--kwargs must be a JSON object (dict), got {type(parsed).__name__}")
    return parsed


def video_prompt_name(value: str) -> str:
    """Derive a single filename component from a prompt file or inline prompt."""
    prompt_file = Path(value)
    if prompt_file.is_file():
        name = prompt_file.stem
        if name.startswith("prompt-"):
            name = name.removeprefix("prompt-")
    else:
        words = value.strip().split(maxsplit=1)
        if not words:
            raise ValueError("prompt must include a filename-safe word")
        name = words[0]

    name = re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip("-._")
    if not name:
        raise ValueError("prompt must include a filename-safe word")
    return name


def video_output_stem(model: str, prompt_name: str, workflow: str, provider: str) -> str:
    """Build the prompt-model-workflow-provider stem used for output files."""
    components = []
    for value in (prompt_name, model, workflow, provider):
        component = re.sub(r"[^A-Za-z0-9._-]+", "-", value).strip("-._")
        if not component:
            raise ValueError("output path components must include filename-safe characters")
        components.append(component)
    return "-".join(components)


def existing_video_output(output_dir: Path, stem: str) -> Path | None:
    """Return the first non-empty base or numbered output file for the stem, if any."""
    index = 1
    while True:
        suffix = "" if index == 1 else f"-{index}"
        output = output_dir / f"{stem}{suffix}.mp4"
        if output.is_file() and output.stat().st_size > 0:
            return output
        if not output.exists():
            return None
        index += 1


def reserve_video_output_path(
    output_dir: Path,
    model: str,
    prompt_name: str,
    workflow: str,
    provider: str,
) -> Path:
    """Reserve a numbered MP4 path using prompt-model-workflow-provider order."""
    output_dir.mkdir(parents=True, exist_ok=True)
    stem = video_output_stem(model, prompt_name, workflow, provider)
    index = 1
    while True:
        suffix = "" if index == 1 else f"-{index}"
        output = output_dir / f"{stem}{suffix}.mp4"
        try:
            with output.open("xb"):
                return output
        except FileExistsError:
            index += 1


def save_images(images: list[Any], output_path: str | os.PathLike[str]) -> None:
    """Save PIL images to an output path or indexed paths if multiple images."""
    if not images:
        return
    out_path = Path(output_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if len(images) == 1:
        images[0].save(out_path)
        log.info(f'Output: path="{out_path}"')
        return
    for idx, img in enumerate(images):
        indexed_path = out_path.parent / f"{out_path.stem}_{idx}{out_path.suffix}"
        img.save(indexed_path)
        log.info(f'Output: path="{indexed_path}" index={idx} ')


def save_media_bytes(items: list[bytes], output_path: str | os.PathLike[str]) -> None:
    """Save raw media bytes to an output path or indexed paths if multiple items."""
    if not items:
        return
    out_path = Path(output_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if len(items) == 1:
        out_path.write_bytes(items[0])
        log.info(f'Output: path="{out_path}"')
        return
    for idx, item in enumerate(items):
        indexed_path = out_path.parent / f"{out_path.stem}_{idx}{out_path.suffix}"
        indexed_path.write_bytes(item)
        log.info(f'Output: path="{indexed_path}" index={idx} ')


def dump_request(request: dict[str, Any], *, limit: int = 120) -> None:
    """Log the request payload with long values (e.g. base64 data) truncated."""
    log.info("Request: %s", _truncate(request, limit))


def _truncate(value: Any, limit: int) -> Any:
    """Return a copy with long strings replaced by prefix and length."""
    if isinstance(value, str):
        if len(value) <= limit:
            return value
        return f"{value[:limit]!r}... <truncated, {len(value)} chars>"
    if isinstance(value, dict):
        return {key: _truncate(item, limit) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [ _truncate(item, limit) for item in value ]
    return value


FAILURE_DATA_KEYS = ("failCode", "failMsg", "costTime", "creditsConsumed", "createTime", "completeTime", "successFlag")


def submit_client(client: Any, provider: str, request: dict[str, Any]) -> Any:
    """Submit a generation; on provider errors log the message plus the request and exit cleanly."""
    dump_request(request)
    try:
        return client.submit(**request)
    except ProviderError as err:
        status = getattr(err, "status_code", None)
        log.error("Provider error: provider=%s status=%s error=%s", provider, status, err)
        log.error("Failed request: %s", _truncate(request, 2000))
        raise SystemExit(1) from None


def report_failure(client: Any, response: Any, request: dict[str, Any] | None = None) -> None:
    """Re-query a failed task once and log everything the provider exposes about it."""
    request_id = response.request_id
    log.error("Task did not complete: task_id=%s error=%s fail_code=%s", request_id, response.error, response.fail_code)
    if request is not None:
        log.error("Failed request: %s", _truncate(request, 2000))
    if not request_id:
        return
    try:
        fresh = client.status(request_id)
    except Exception as err:  # pylint: disable=broad-exception-caught
        log.error("Re-query failed: %s", err)
        return
    log.error("Re-query task %s: status=%s error=%s", request_id, fresh.status, fresh.error)
    if fresh.task_params is not None:
        params = fresh.task_params if isinstance(fresh.task_params, str) else json.dumps(fresh.task_params, ensure_ascii=False)
        log.error("Provider-echoed params: %s", _truncate(params, 4000))
    raw = fresh.raw_response if isinstance(fresh.raw_response, dict) else {}
    raw_data = raw.get("data")
    data = raw_data if isinstance(raw_data, dict) else {}
    for key in FAILURE_DATA_KEYS:
        if key in data:
            log.error("  %s: %s", key, data[key])


def process_response(client: Any, response: Any, output_path: str | os.PathLike[str] | None) -> None:
    log.info(f"Response: {response}")
    log.info(f"Media URL: {response.media_url}")
    if response.media_url and response.status == "completed":
        _bytes = response.bytes
        _images = response.images
        log.info(f'Media: items={len(_bytes)} bytes={[len(b) for b in _bytes]} images={_images} save={output_path is not None}')
        if output_path:
            if _images:
                save_images(_images, output_path)
            else:
                save_media_bytes(_bytes, output_path)

    log.debug(f"Response JSON: {json.dumps(response.as_dict(), indent=2)}")

    stats = client.resources.stats.records()
    log.debug(f"Stats JSON: {json.dumps(stats, indent=2)}")
