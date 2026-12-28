"""Manually generate a VidLab video with optional reference images."""

# pylint: disable=invalid-name

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from cli.client import Client
from srv.logger import init, log
from test.helpers import (
    existing_video_output,
    process_response,
    report_failure,
    reserve_video_output_path,
    submit_client,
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
    parser = argparse.ArgumentParser(description="Generate a VidLab video with optional reference images")
    parser.add_argument("--model", required=True, help="VidLab video model identifier")
    parser.add_argument("--prompt", required=True, help="Prompt text or path to a UTF-8 text file")
    parser.add_argument("--image", help="Starting image URL or local path (selects image-to-video)")
    parser.add_argument(
        "--reference-image",
        "--ref",
        dest="reference_images",
        action="append",
        default=[],
        help="Reference image URL or local path; repeat for R2V (cite as @Image 1, @Image 2 in the prompt)",
    )
    parser.add_argument(
        "--ref-video",
        dest="ref_videos",
        action="append",
        default=[],
        help="Reference video clip URL or local path; repeat (cite as @Video 1 in the prompt)",
    )
    parser.add_argument(
        "--ref-audio",
        dest="ref_audios",
        action="append",
        default=[],
        help="Reference audio clip URL or local path; repeat (cite as @Audio 1 in the prompt)",
    )
    parser.add_argument("--end-image", help="Last-frame image URL or local path (models that take end_image)")
    parser.add_argument("--duration", type=_positive_int, default=5, help="Duration in seconds (default: 5)")
    parser.add_argument(
        "--resolution",
        default="720p",
        help="VidLab resolution preset (default: 720p)",
    )
    parser.add_argument("--ar", default="16:9", help="Aspect ratio (default: 16:9)")
    args = parser.parse_args()

    if args.image and args.reference_images:
        parser.error("--image and --reference-image cannot be used together")

    if not os.environ.get("VIDLAB_API_KEY"):
        parser.error("VIDLAB_API_KEY environment variable not set")

    if args.reference_images:
        workflow = "r2v"
    elif args.image:
        workflow = "i2v"
    else:
        workflow = "t2v"
    existing = existing_video_output(
        REPOSITORY_ROOT / "tmp",
        video_output_stem(args.model, video_prompt_name(args.prompt), workflow, "vidlab"),
    )
    if existing is not None:
        log.info('Output already exists, skipping generation: path="%s"', existing)
        return
    output = reserve_video_output_path(
        REPOSITORY_ROOT / "tmp",
        args.model,
        video_prompt_name(args.prompt),
        workflow,
        "vidlab",
    )
    client = Client(provider="vidlab")
    log.info(
        'VidLab request: model="%s" workflow="%s" images=%d videos=%d audios=%d output="%s"',
        args.model,
        workflow,
        len(args.reference_images) + (1 if args.image else 0),
        len(args.ref_videos),
        len(args.ref_audios),
        output,
    )
    try:
        request = {
            "model": args.model,
            "prompt": _read_prompt(args.prompt),
            "workflow": workflow,
            "duration": args.duration,
            "resolution": args.resolution,
            "aspect_ratio": args.ar,
        }
        if args.image:
            request["image"] = args.image
        elif args.reference_images:
            request["image"] = list(args.reference_images)
        if args.ref_videos:
            request["videos"] = list(args.ref_videos)
        if args.ref_audios:
            request["audios"] = list(args.ref_audios)
        if args.end_image:
            request["end_image"] = args.end_image
        response = submit_client(client, "VidLab", request)
        if response.status != "completed":
            report_failure(client, response, request)
            raise SystemExit(1)
        process_response(client, response, output)
        if not output.is_file() or output.stat().st_size == 0:
            raise RuntimeError(f"VidLab generation {response.request_id} produced no video at {output}")
        log.info('Output: path="%s"', output)
    finally:
        client.close()
        if output.exists() and output.stat().st_size == 0:
            output.unlink()


if __name__ == "__main__":
    main()
