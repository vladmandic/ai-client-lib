# KIE API Notes

Verified: 2026-09-07

Source: https://docs.kie.ai/

Verified model examples:

- [Seedream5.0 Pro - Text to Image](https://docs.kie.ai/market/seedream/5-pro-text-to-image)
- [Kling 3.0 Omni Image To Video](https://docs.kie.ai/market/kling/v3-omni-image-to-video)

## API shape

- All generation tasks are asynchronous.
- Requests use JSON with `Authorization: Bearer <API_KEY>` and `Content-Type: application/json`.
- Successful task creation returns HTTP 200 and a `task_id`; HTTP 200 means the task was created, not completed.
- Results are obtained either through a callback URL supplied in the request or by polling the query-record-info API with the task ID.
- Generated media is retained for 14 days; log metadata is retained for 2 months.
- The documented default limit is up to 20 new generation requests per 10 seconds, with commonly more than 100 concurrent running tasks. HTTP 429 requests are rejected and do not enter the queue.
- Verified server: `https://api.kie.ai`.
- Verified create endpoint: `POST /api/v1/jobs/createTask`.
- Verified task details endpoint: `GET /api/v1/jobs/recordInfo?taskId=<task_id>`.
- Creation response uses `data.taskId`.

## Media and workflows

- KIE exposes multiple model APIs through its market/playground. Exact parameters and output formats are model-specific.
- The general documentation confirms asynchronous image/video generation tasks, but the common guide does not establish that every requested workflow is available for every model.
- Local paths are uploaded through `POST https://kieai.redpandaai.co/api/file-stream-upload`; the returned `data.downloadUrl` (or `data.fileUrl`) is passed to model generation. Uploaded files are temporary and should be downloaded or migrated before expiry.

## Verified capability examples

- `seedream/5-pro-text-to-image`: demonstrates the text-to-image schema: a text `prompt` plus model-specific fields such as `aspect_ratio`, `quality`, and `output_format`. The adapter infers this workflow from the model name rather than matching this exact identifier.
- `kling-3.0-omni/image-to-video`: demonstrates the image-to-video schema: a text `prompt` and exactly one image URL in `input.image_urls`; HTTP, HTTPS, and OSS URLs are accepted. The adapter infers this workflow from the model name rather than matching this exact identifier.
- `wan/3-0-video`: reference-image video generation uses `input.reference_image_urls` (up to 10 references), not `image_urls`.
- `nano-banana-2`: demonstrates an image-generation model whose name does not contain a workflow token; with no media input it defaults to text-to-image, and reference images use `input.image_input`.
- `z-image`: demonstrates an image-generation model whose name does not contain a workflow token; with no media input it defaults to text-to-image.
- `pixverse-v6/text-to-video`: confirms the generic text-to-video task shape and fields such as `aspect_ratio`, `quality`, `duration`, and audio/multi-clip switches.
- `pixverse-v6/image-to-video`: confirms image-to-video with `input.image_urls`, up to two HTTP/HTTPS/OSS image URLs, and video options such as duration and quality.
- `minimax-h3/text-to-video`: confirms text-to-video fields including required `aspect_ratio` and duration.
- `minimax-h3/image-to-video`: confirms image-to-video using `first_frame_url` and/or `last_frame_url`, rather than `image_urls`.
- `muse/video-2-0`: single model for create/edit/continue; reference images use `reference_images` (up to 20, cited as `@Image1`, `@Image2`, ... in the prompt), edits use `reference_videos`, continuations use `previous_video`; duration is 4-30 whole seconds, resolution is `720p` only. For an image-as-opening-frame request the adapter sends a single image as `first_frame_url` when the workflow is image-to-video, and as `reference_images` with workflow `r2v` (test CLI: `--image` selects first-frame, `--ref` selects `reference_images`).
- Both examples accept an optional `callBackUrl` and can be polled through the unified task-details endpoint.

## Validated reference-to-video models

Validated against the docs.kie.ai OpenAPI schemas (2026-12-29) and encoded in
`cli/kie.py` `MODEL_LIMITS`; every listed model is validated locally before
submit (reference counts, resolution spelling, aspect value, duration bounds,
audio-switch field). Models not listed keep the legacy pass-through.

| Model slug | Preset | Duration | img / vid / aud refs | Audio switch |
| --- | --- | --- | --- | --- |
| `magi-2/reference-to-video` | 1080p only (lowercase) | 4-30 s | 10 / 5 / 5 (`reference_audio_urls`) | `generate_audio` |
| `muse/video-2-0` | 720p only | 4-30 s or `-1` (auto) | 20 / 5 / 5 (`reference_audios`); aspect field is `ratio`, not `aspect_ratio` | none (sound always) |
| `pixverse-v7/reference-to-video` | `quality`: 480p/720p/1080p/2k | 3-60 s | 30 (`image_references`, cited `@Image1`...) / 5 / 5 (`audio_references`, cited `@Audio1`...) | `generate_audio_switch` |
| `kling-4.0/reference-to-video` | 720p/1080p/4k (lowercase) | 3-30 s | 10 (`image_urls`, cited `@image_1`...) / 5 / 3 (`voices`, cited `@Voice1`...) | none (native audio) |
| `happywan/video` | 480P/720P/1080P (uppercase); auto aspect value is `adaptive` | 2-45 s or `-1` | 50 / 10 / 10 (`reference_audio_urls`) | `audio` |
| `happywan/video-prime` | as above plus 4K (adds `UHD`/`DCI` aspects and HDR at 4K) | 2-45 s or `-1` | 50 / 10 / 10 (`reference_audio_urls`) | `audio` |

The `audios` kwarg holds reference audio clips (local paths upload through
the file-stream upload; URLs pass through) and lands in the per-model field
above. Named-reference models (`audio_references`, `voices`) get positional
names `Audio1`/`Voice1`... so a prompt can cite them. A model's missing
audio-switch field is dropped with a log line; a wrong resolution/aspect/
duration/count raises `CapabilityError` before the call.

## Manual video generation

Use `test/test-kie-video.py` to generate an individual video. Repeat `--image` to provide multiple reference images where supported by the selected model; local image paths are uploaded automatically. Add `--ref-audio` (repeatable) for reference audio clips. `--prompt` accepts either literal text or a path to a UTF-8 text file. The output is saved as `tmp/kie-<model>-<n>.mp4` with an incrementing number to avoid overwriting existing videos.

```bash
source venv/bin/activate
export KIE_API_KEY=...
python test/test-kie-video.py \
  --model wan/3-0-video \
  --prompt samples/prompt-madmax.txt \
  --image samples/char-madmax.jpg \
  --duration 5 \
  --resolution 720p \
  --ar auto
```

Duration defaults to 5 seconds, resolution to `720p`, and aspect ratio to `16:9`. KIE fields and allowed reference counts are model-specific; use values supported by the selected model.

## Implementation mapping

- `submit`: automatically uploads local media if needed, posts the creation payload to `POST /api/v1/jobs/createTask`, and polls `GET /api/v1/jobs/recordInfo?taskId=<task_id>` until a terminal state (`success` -> `completed`, `fail` -> `failed`).
- `submit_async`: creates the task with `callBackUrl` set to the caller's webhook URL and returns the queued response with `taskId` immediately.
- `status`: queries `GET /api/v1/jobs/recordInfo?taskId=<task_id>` and normalizes the task status and `resultJson` payload.
- `cancel`: raises `CapabilityError("KIE cancellation is not documented")`.
- Media upload: local image/video files are uploaded automatically via multipart form post to `POST https://kieai.redpandaai.co/api/file-stream-upload` (`uploadPath="media"`), extracting `downloadUrl` or `fileUrl`.
- Media extraction: automatically extracts media URLs from `resultUrls`, `fileUrl`, `downloadUrl`, or `response`, enabling lazy `.bytes` download and `.images` PIL conversion on the `Response` object.
- Retries: retries HTTP 429 and 5xx responses using exponential backoff with jitter.

## Known gaps

- The two pages are schema examples, not an allowlist. Any KIE model whose name contains a supported workflow token is validated generically; provider-specific fields remain in `kwargs`.
- Models without a recognizable workflow token default to text-to-image when no media is supplied, image-to-image when an image is supplied, and video-to-video when a video is supplied.
- Model family conventions are handled automatically (Seedream defaults `quality="basic"` and `aspect_ratio="1:1"`, Wan 3.0 uses `reference_image_urls`, Banana/z-image models use `image_input`, MiniMax models use `first_frame_url`, other image models use `image_urls`). Additional parameters are passed via `kwargs`.
- Cancellation is not documented by KIE and raises `CapabilityError`.
