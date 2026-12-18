"""Manually generate a Fal video with an optional starting image."""

# pylint: disable=invalid-name

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from cli.fal import Fal
from srv.logger import init, log
from test.helpers import (
    dump_request,
    existing_video_output,
    process_response,
    report_failure,
    reserve_video_output_path,
    video_output_stem,
    video_prompt_name,
)

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent


def _positive_int(value: str) -> int:
    try:
        number = int(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("must be a positive integer") from error
    if number <= 0:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return number


def _read_prompt(value: str) -> str:
    prompt_file = Path(value)
    if prompt_file.is_file():
        return prompt_file.read_text(encoding="utf-8")
    return value


def main() -> None:
    init()
    parser = argparse.ArgumentParser(description="Generate a Fal video with an optional starting image")
    parser.add_argument("--model", required=True, help="Fal video model endpoint")
    parser.add_argument("--prompt", required=True, help="Prompt text or path to a UTF-8 text file")
    parser.add_argument("--image", help="Starting image URL or local path (uses image-to-video)")
    parser.add_argument("--duration", type=_positive_int, default=5, help="Duration in seconds (default: 5)")
    parser.add_argument("--resolution", default="720p", help="Video resolution preset (default: 720p)")
    parser.add_argument("--ar", default="16:9", help="Aspect ratio (default: 16:9)")
    args = parser.parse_args()

    if not os.environ.get("FAL_API_KEY"):
        parser.error("FAL_API_KEY environment variable not set")

    workflow = "i2v" if args.image else "t2v"
    existing = existing_video_output(
        REPOSITORY_ROOT / "tmp",
        video_output_stem(args.model, video_prompt_name(args.prompt), workflow, "fal"),
    )
    if existing is not None:
        log.info('Output already exists, skipping generation: path="%s"', existing)
        return
    output = reserve_video_output_path(
        REPOSITORY_ROOT / "tmp",
        args.model,
        video_prompt_name(args.prompt),
        workflow,
        "fal",
    )
    client = Fal()
    log.info('Fal request: model="%s" workflow="%s" output="%s"', args.model, workflow, output)
    try:
        request: dict[str, Any] = {
            "model": args.model,
            "prompt": _read_prompt(args.prompt),
            "workflow": workflow,
            "duration": args.duration,
            "resolution": args.resolution,
            "aspect_ratio": args.ar,
        }
        if args.image:
            request["image"] = args.image
        dump_request(request)
        response = client.submit(**request)
        if response.status != "completed":
            report_failure(client, response)
            raise RuntimeError(f"Fal generation {response.request_id} did not complete: {response.error}")
        process_response(client, response, output)
        if not output.is_file() or output.stat().st_size == 0:
            raise RuntimeError(f"Fal generation {response.request_id} produced no video at {output}")
        log.info('Output: path="%s"', output)
    finally:
        client.close()
        if output.exists() and output.stat().st_size == 0:
            output.unlink()


if __name__ == "__main__":
    main()
