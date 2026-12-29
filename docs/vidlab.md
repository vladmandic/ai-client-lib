# VidLab

The `vidlab` provider uses the [VidLab generations API](https://docs.vidlab.ai/quickstart) at `https://vidlab.ai/v1`.

## Credentials

Set `VIDLAB_API_KEY` or pass `api_key` when constructing a client. Requests use Bearer authentication. Keep the key in an environment variable or secret store, never in source code.

## Supported models and workflows

| Model | Workflows |
| --- | --- |
| `nano-banana-2` | `text-to-image` (`t2i`), `image-to-image` (`i2i`) |
| `gpt-image-2` | `text-to-image` (`t2i`), `image-to-image` (`i2i`) |
| `magi-2` | `text-to-video` (`t2v`), `image-to-video` (`i2v`), `reference-to-video` (`r2v`; no `image_mode` field - images are always references) |
| `seedance-2.5-flash` | `text-to-video` (`t2v`), `image-to-video` (`i2v`) |
| `seedance-2.6`, `seedance-2.6-flash` | `t2v`, `i2v`, `r2v` |
| `wan-3.0` | `text-to-video` (`t2v`), `image-to-video` (`i2v`) |
| `wan-4-preview`, `wan-4-prime` | `t2v`, `i2v`, `r2v` |
| `muse-video-2`, `muse-video-2-enhanced` | `r2v` (reference-media generation) |
| `pixverse-v7` | `t2v`, `i2v`, `r2v` |
| `kling-4.0` | `t2v`, `i2v`, `r2v` (image references + a single reference clip; no audio references) |

Model-specific input options are passed through as keyword arguments. For example, video generation accepts `duration=5`; see the official model pages for each model's supported fields and constraints.

## Reference media

Every video model reads the same reference fields, so the adapter accepts them as keyword arguments on `submit`/`submit_async` and uploads/localises them exactly like `image`:

- `videos=[...]` - reference clips (`@Video 1`..`@Video N` in the prompt); the `video` submit argument is the first clip.
- `audios=[...]` - reference sounds (`@Audio 1`..`@Audio N`).
- `end_image=...` - the closing frame, where the model takes one.
- `image_mode="reference"|"first_frame"` - explicit; `"reference"` is sent automatically for `r2v` on models that accept the field. `"first_frame"` cannot be combined with extra images, videos or audios.

```python
response = client.submit(
    model="magi-2",
    workflow="r2v",
    prompt="The dancer in @Image 1 moves like the dancer in @Video 1 to the beat of @Audio 1",
    image="samples/char-dancer.jpg",
    videos=["samples/clip-dance.mp4"],
    audios=["samples/beat.mp3"],
    duration=8,
)
```

Per-model input params (checked client-side before submitting, see `cli.vidlab.MODEL_LIMITS`; cross-checked against `GET /v1/models/{id}` 2026-12-29 — a mismatch raises `CapabilityError` instead of VidLab's `400 invalid_input`):

| Model | images | videos | audios | `image_mode` | `generate_audio` | `end_image` | resolution | duration |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `magi-2` | 10 | 5 | 5 | no | yes | no | 1080p | 4-30 s |
| `muse-video-2` | 20 | 5 | 5 | yes | **no** (sound is always generated) | no | 720p | 4-30 s |
| `muse-video-2-enhanced` | 10 | 5 | 5 | yes | **no** | no | 1080p | 4-30 s |
| `pixverse-v7` | 30 | 5 | 5 | yes | yes | no | 480p/720p/1080p/2k | 3-60 s |
| `seedance-2.6` | 30 | 10 | 10 | yes | yes | yes | 720p/1080p/4k | 4-30 s |
| `seedance-2.6-flash` | 10 | 5 | 5 | yes | yes | yes | 720p/1080p | 4-30 s |
| `wan-4-prime`, `wan-4-preview` | 50 | 10 | 10 | yes | yes | yes | 480p/720p/1080p | 2-45 s |
| `kling-4.0` | 10 | **1** (singular `video` field, no `videos` array) | **0** (refs dropped with a log line) | yes | **no** (native audio always) | no | 720p/1080p | 3-30 s |

`aspect_ratio` values per model follow the same table (`muse-video-2-enhanced` takes no 21:9; `pixverse-v7` additionally 3:2/2:3; `adaptive` everywhere except magi-2/muse; `kling-4.0` takes only 16:9/9:16/1:1). A `generate_audio` kwarg on a model that takes no such field is dropped with a log line (the muse models and `kling-4.0` always generate sound); everything else refuses locally.

`kling-4.5-preview` is intentionally left out until its Omni Reference support ships (today: text-to-video plus a single first-frame `image`/`end_image`; the adapter's image list already covers that).

## Synchronous generation

`submit` creates a generation and polls `GET /v1/generations/{id}?wait=...` until it succeeds or fails. On success, the normalized response exposes output URLs through `media_url`; `.bytes` and `.images` download those outputs.

```python
from cli import Client

with Client("vidlab") as client:
    response = client.submit(
        model="nano-banana-2",
        workflow="t2i",
        prompt="A red fox on a snowy alpine ridge at sunrise",
        resolution="0.5k",
        aspect_ratio="1:1",
        max_cost_usd=0.25,
    )
    response.images[0].save("fox.png")
```

For image-to-image or image-to-video, pass a local file or public URL as `image`; `image` also accepts a list of references. Local files are uploaded to `POST /v1/uploads` and the returned URLs are sent in the generation request. Public HTTPS URLs and base64 data URLs pass through unchanged.

```python
response = client.submit(
    model="wan-3.0",
    workflow="i2v",
    prompt="Animate the scene with a slow camera push toward the horizon",
    image="samples/char-natgeo.jpg",
    duration=5,
    resolution="480p",
)
response.bytes[0]  # MP4 file bytes
```

For reference-to-video (e.g. `muse-video-2`, up to 20 reference images cited as `@Image 1`..`@Image 20` in the prompt), pass the references as a list with `workflow="r2v"`; the adapter then adds `image_mode: "reference"` so a single image is used as a reference instead of a first frame:

```python
response = client.submit(
    model="muse-video-2",
    workflow="r2v",
    prompt="A slow push-in on the product in @Image 1",
    image=["samples/char-product.jpg"],
    duration=5,
)
```

With `workflow="i2v"` and a single image the adapter sends no `image_mode`, which the model interprets as first-frame (the default for one image alone).

VidLab accepts a `max_cost_usd` limit at the top level of the request. Pass it as a keyword argument to prevent a generation from exceeding a chosen amount.

## Asynchronous generation and webhooks

`submit_async` sends the supplied webhook URL as `webhook_url` and returns the queued `Response` immediately:

```python
response = client.submit_async(
    model="kling-4.0",
    workflow="t2v",
    prompt="A slow push-in on a perfume bottle on wet black stone",
    webhook="https://example.com/api/webhook",
    duration=5,
)
print(response.request_id, response.status)
```

VidLab webhooks contain the generation ID and status, not its outputs. The callback receiver should call `client.status(response.request_id)` to retrieve the authoritative result. Webhook callbacks are not signed by VidLab, so verify the generation by reading it with the API key before acting on the callback. `status` supports VidLab's long-poll `wait` parameter from 0 to 60 seconds.

Cancellation and video-to-video are not documented for these models and raise `CapabilityError`.

## API lifecycle

- Upload local media: `POST /v1/uploads` with raw bytes and its media type.
- Submit: `POST /v1/generations` with `{model, input, webhook_url?}`.
- Status: `GET /v1/generations/{id}?wait=...`.
- Output URLs are returned in `data.outputs`; the response adapter exposes them as `media_url`.
- Every submission sends a fresh `Idempotency-Key` unless `idempotency_key` is provided.

See the official [quickstart](https://docs.vidlab.ai/quickstart), [go-live checklist](https://docs.vidlab.ai/go-live), [image models](https://docs.vidlab.ai/models/nano-banana-2), and [video models](https://docs.vidlab.ai/models/seedance-2.5-flash) for current request schemas and limits.
