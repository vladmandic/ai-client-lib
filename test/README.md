# Test Notes

This directory contains standalone smoke test scripts and session logs for each provider adapter and the unified client.

## Test Scripts

- `test.client`: Unified `Client` CLI test runner
- `test.fal`: Direct `Fal` provider CLI test runner
- `test.kie`: Direct `Kie` provider CLI test runner
- `test/test-fal-video.py`: Manual Fal video-generation CLI
- `test/test-kie-video.py`: Manual KIE video-generation CLI
- `test/test-pixverse-video.py`: Manual PixVerse video-generation CLI (`--image` for I2V, repeat `--reference-image`/`--ref` for image-based R2V; prompt references are named `@reference1`, `@reference2`, ...)
- `test/test-vidlab-video.py`: Manual VidLab video-generation CLI (`--image` for I2V, repeat `--reference-image`/`--ref` for image-based R2V, `--ref-video`/`--ref-audio` for reference clips/sounds, `--end-image` for the last frame; prompt references are named `@Image 1`, `@Video 1`, `@Audio 1`, ...)
- `test.byteplus`: Direct `BytePlus` provider CLI test runner
- `test.pixverse`: Direct `Pixverse` provider CLI test runner
- `test.luma`: Direct `Luma` provider CLI test runner
- `test.vidlab`: VidLab unified client smoke-test runner
- `test.higgsfield`: Higgsfield unified client smoke-test runner
- `test.runware`: Runware unified client smoke-test runner
- `test.seeapi`: SeeAPI unified client smoke-test runner

Manual video outputs are saved under repository-root `tmp/` as
`<prompt-name>-<model>-<workflow>-<provider>.mp4` (for example,
`madmax-v7-r2v-pixverse.mp4`). Prompt filenames use the stem with a leading
`prompt-` removed; inline prompts use their first word. A numeric suffix is
added if the output already exists.

## Running Tests

Ensure your virtual environment is activated and the corresponding provider API key is set in your environment (e.g. `FAL_API_KEY`, `KIE_API_KEY`, `BYTEPLUS_API_KEY`, `PIXVERSE_API_KEY`, `LUMA_API_KEY`, `RUNWARE_API_KEY`, `SEEAPI_API_KEY`).

Higgsfield uses `HIGGSFIELD_API_KEY` containing `KEY_ID:KEY_SECRET`. Run its full model/workflow matrix with `python -m test.higgsfield --all`.

Example:

```bash
python -m test.client --provider kie --model z-image --output samples/output-kie.png --prompt "stylish photo of a mountain"
```

## Provider Session Logs

Per-provider session logs and example outputs are recorded in:

- [client.md](client.md)
- [kie.md](kie.md)
- [fal.md](fal.md)
- [byteplus.md](byteplus.md)
- [pixverse.md](pixverse.md)
- [luma.md](luma.md)
- [vidlab.md](vidlab.md)
- [higgsfield.md](higgsfield.md)
- [runware.md](runware.md)
- [seeapi.md](seeapi.md)
