"""Manually generate a KIE video with optional reference images."""

# pylint: disable=invalid-name

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from cli.kie import Kie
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
    parser = argparse.ArgumentParser(description="Generate a KIE video with optional reference images")
    parser.add_argument("--model", required=True, help="KIE video model identifier")
    parser.add_argument("--prompt", required=True, help="Prompt text or path to a UTF-8 text file")
    parser.add_argument("--image", help="Starting image URL or local path (selects image-to-video)")
    parser.add_argument(
        "--reference-image",
        "--ref",
        dest="reference_images",
        action="append",
        default=[],
        help="Reference image URL or local path; repeat for R2V (up to 20; cite as @Image1, @Image2 in the prompt)",
    )
    parser.add_argument(
        "--ref-audio",
        dest="ref_audios",
        action="append",
        default=[],
        help="Reference audio URL or local path; repeat for R2V (placed per model: reference_audio_urls / reference_audios / audio_references / voices - cite named ones as @Audio1, @Voice1 in the prompt)",
    )
    parser.add_argument("--duration", type=_positive_int, default=5, help="Duration in seconds (default: 5)")
    parser.add_argument("--resolution", default="720p", help="Video resolution (default: 720p)")
    parser.add_argument("--ar", default="16:9", help="Aspect ratio (default: 16:9)")
    args = parser.parse_args()

    if args.image and args.reference_images:
        parser.error("--image and --reference-image cannot be used together")
    if len(args.reference_images) > 20:
        parser.error("KIE reference-to-video accepts at most 20 reference images")
    if args.ref_audios and not (args.image or args.reference_images):
        parser.error("--ref-audio requires --image or --reference-image (reference-to-video workflow)")

    if not os.environ.get("KIE_API_KEY"):
        parser.error("KIE_API_KEY environment variable not set")

    if args.reference_images or args.ref_audios:
        workflow = "r2v"
    elif args.image:
        workflow = "i2v"
    else:
        workflow = "t2v"
    existing = existing_video_output(
        REPOSITORY_ROOT / "tmp",
        video_output_stem(args.model, video_prompt_name(args.prompt), workflow, "kie"),
    )
    if existing is not None:
        log.info('Output already exists, skipping generation: path="%s"', existing)
        return
    output = reserve_video_output_path(
        REPOSITORY_ROOT / "tmp",
        args.model,
        video_prompt_name(args.prompt),
        workflow,
        "kie",
    )
    client = Kie()
    log.info(
        'KIE request: model="%s" workflow="%s" images=%d output="%s"',
        args.model,
        workflow,
        len(args.reference_images) + (1 if args.image else 0),
        output,
    )
    try:
        request = {
            "model": args.model,
            "prompt": _read_prompt(args.prompt),
            "workflow": workflow,
            "duration": args.duration,
            "resolution": args.resolution,
            "ratio": args.ar,
        }
        if args.image:
            request["image"] = args.image
        elif args.reference_images:
            request["image"] = list(args.reference_images)
        if args.ref_audios:
            request["audios"] = list(args.ref_audios)
        response = submit_client(client, "KIE", request)
        if response.status != "completed":
            report_failure(client, response, request)
            raise SystemExit(1)
        process_response(client, response, output)
        if not output.is_file() or output.stat().st_size == 0:
            raise RuntimeError(f"KIE task {response.request_id} produced no video at {output}")
        log.info('Output: path="%s"', output)
    finally:
        client.close()
        if output.exists() and output.stat().st_size == 0:
            output.unlink()


if __name__ == "__main__":
    main()
