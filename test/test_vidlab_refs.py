"""Unit tests for VidLab reference-media payload handling (no network)."""

from __future__ import annotations

import os
from typing import Any

from cli.core import CapabilityError
from cli.vidlab import Vidlab

IMAGE = "https://cdn.example.com/char.jpg"
CLIP = "https://cdn.example.com/clip.mp4"
SOUND = "https://cdn.example.com/beat.mp3"


def _client() -> Vidlab:
    return Vidlab(api_key="test-key")


def _payload(client: Vidlab, *, model: str, prompt: str = "p", image: Any = None, video: Any = None, workflow: str | None = None, **kwargs: Any) -> dict[str, Any]:
    return client._payload(  # pylint: disable=protected-access
        model,
        prompt,
        image,
        video,
        workflow,
        kwargs,
        "test-cid",
        "test-key",
    )


def test_r2v_single_image_sets_image_mode_reference() -> None:
    body = _payload(_client(), model="seedance-2.6", image=IMAGE, workflow="r2v")
    assert body["input"]["images"] == [IMAGE]
    assert body["input"]["image_mode"] == "reference"


def test_magi2_omits_image_mode_for_r2v() -> None:
    body = _payload(_client(), model="magi-2", image=IMAGE, workflow="r2v")
    assert body["input"]["images"] == [IMAGE]
    assert "image_mode" not in body["input"]


def test_unknown_model_keeps_legacy_image_mode_heuristic() -> None:
    body = _payload(_client(), model="vidlab-video-2", image=IMAGE, workflow="r2v")
    assert body["input"]["image_mode"] == "reference"


def test_video_argument_becomes_reference_clip() -> None:
    body = _payload(_client(), model="magi-2", image=IMAGE, video=CLIP, workflow="r2v")
    assert body["input"]["images"] == [IMAGE]
    assert body["input"]["videos"] == [CLIP]


def test_videos_kwarg_appends_reference_clips() -> None:
    body = _payload(_client(), model="magi-2", image=IMAGE, videos=[CLIP], workflow="r2v")
    assert body["input"]["videos"] == [CLIP]


def test_audios_kwarg_passes_through() -> None:
    body = _payload(_client(), model="magi-2", image=IMAGE, audios=[SOUND], workflow="r2v")
    assert body["input"]["audios"] == [SOUND]


def test_end_image_passes_through() -> None:
    body = _payload(_client(), model="seedance-2.6", image=IMAGE, end_image=CLIP, workflow="r2v")
    assert body["input"]["end_image"] == CLIP


def test_reference_count_caps_are_enforced() -> None:
    client = _client()
    try:
        _payload(client, model="seedance-2.6-flash", image=[IMAGE] * 11, workflow="r2v")
    except CapabilityError as exc:
        assert "at most 10 reference images" in str(exc)
    else:
        raise AssertionError("expected CapabilityError for 11 images on seedance-2.6-flash")
    try:
        _payload(client, model="magi-2", image=IMAGE, videos=[CLIP] * 6, workflow="r2v")
    except CapabilityError as exc:
        assert "at most 5 reference videos" in str(exc)
    else:
        raise AssertionError("expected CapabilityError for 6 videos on magi-2")
    try:
        _payload(client, model="magi-2", image=IMAGE, audios=[SOUND] * 6, workflow="r2v")
    except CapabilityError as exc:
        assert "at most 5 reference audios" in str(exc)
    else:
        raise AssertionError("expected CapabilityError for 6 audios on magi-2")


def test_first_frame_mode_rejects_extra_media() -> None:
    client = _client()
    try:
        _payload(client, model="seedance-2.6", image=[IMAGE, CLIP], image_mode="first_frame", workflow="r2v")
    except CapabilityError as exc:
        assert "cannot be combined" in str(exc)
    else:
        raise AssertionError("expected CapabilityError for first_frame with extra images")
    try:
        _payload(client, model="seedance-2.6", image=IMAGE, image_mode="first_frame", audios=[SOUND], workflow="r2v")
    except CapabilityError as exc:
        assert "cannot be combined" in str(exc)
    else:
        raise AssertionError("expected CapabilityError for first_frame with audio")


def test_explicit_image_mode_rejected_on_magi2() -> None:
    try:
        _payload(_client(), model="magi-2", image=IMAGE, image_mode="reference", workflow="r2v")
    except CapabilityError as exc:
        assert "does not accept image_mode" in str(exc)
    else:
        raise AssertionError("expected CapabilityError for image_mode on magi-2")


def test_invalid_image_mode_value_rejected() -> None:
    try:
        _payload(_client(), model="seedance-2.6", image=IMAGE, image_mode="subject", workflow="r2v")
    except CapabilityError as exc:
        assert "first_frame" in str(exc)
    else:
        raise AssertionError("expected CapabilityError for unknown image_mode")


def test_local_files_are_uploaded_before_submit(monkeypatch, tmp_path) -> None:
    client = _client()
    for name in ("char.jpg", "beat.mp3"):
        (tmp_path / name).write_bytes(b"x")
    calls: list[str] = []

    def fake_prepare(media: str | os.PathLike[str], correlation_id: str, api_key: str) -> str:  # pylint: disable=unused-argument
        calls.append(os.fspath(media))
        return f"https://vidlab.ai/uploads/{os.path.basename(os.fspath(media))}"

    monkeypatch.setattr(client, "_prepare_file", fake_prepare)  # pylint: disable=protected-access
    body = _payload(
        client,
        model="magi-2",
        image=str(tmp_path / "char.jpg"),
        audios=[str(tmp_path / "beat.mp3")],
        workflow="r2v",
    )

    assert sorted(calls) == sorted([str(tmp_path / "char.jpg"), str(tmp_path / "beat.mp3")])
    assert body["input"]["images"] == ["https://vidlab.ai/uploads/char.jpg"]
    assert body["input"]["audios"] == ["https://vidlab.ai/uploads/beat.mp3"]


def test_videos_kwarg_must_be_a_list() -> None:
    try:
        _payload(_client(), model="magi-2", image=IMAGE, videos=CLIP, workflow="r2v")
    except ValueError as exc:
        assert "list" in str(exc)
    else:
        raise AssertionError("expected ValueError for a non-list videos kwarg")


def test_generate_audio_dropped_on_models_that_refuse_it() -> None:
    body = _payload(_client(), model="muse-video-2", image=IMAGE, generate_audio=False, workflow="r2v")
    assert "generate_audio" not in body["input"]
    body = _payload(_client(), model="muse-video-2-enhanced", image=IMAGE, generate_audio=True, workflow="r2v")
    assert "generate_audio" not in body["input"]


def test_generate_audio_passes_through_on_models_that_take_it() -> None:
    body = _payload(_client(), model="magi-2", image=IMAGE, generate_audio=False, workflow="r2v")
    assert body["input"]["generate_audio"] is False


def test_generate_audio_must_be_boolean() -> None:
    try:
        _payload(_client(), model="magi-2", image=IMAGE, generate_audio="yes", workflow="r2v")
    except CapabilityError as exc:
        assert "true or false" in str(exc)
    else:
        raise AssertionError("expected CapabilityError for a non-boolean generate_audio")


def test_end_image_rejected_on_models_that_take_none() -> None:
    for model in ("magi-2", "muse-video-2", "pixverse-v7", "kling-4.0"):
        try:
            _payload(_client(), model=model, image=IMAGE, end_image=CLIP, workflow="r2v")
        except CapabilityError as exc:
            assert "end_image" in str(exc)
        else:
            raise AssertionError(f"expected CapabilityError for end_image on {model}")


def test_resolution_validated_per_model() -> None:
    try:
        _payload(_client(), model="muse-video-2", image=IMAGE, resolution="1080p", workflow="r2v")
    except CapabilityError as exc:
        assert "720p" in str(exc)
    else:
        raise AssertionError("expected CapabilityError for 1080p on muse-video-2")
    body = _payload(_client(), model="magi-2", image=IMAGE, resolution="1080P", workflow="r2v")
    assert body["input"]["resolution"] == "1080P"  # case-insensitive check, value untouched


def test_aspect_ratio_validated_per_model() -> None:
    try:
        _payload(_client(), model="muse-video-2-enhanced", image=IMAGE, aspect_ratio="21:9", workflow="r2v")
    except CapabilityError as exc:
        assert "aspect_ratio" in str(exc)
    else:
        raise AssertionError("expected CapabilityError for 21:9 on muse-video-2-enhanced")


def test_duration_validated_per_model() -> None:
    try:
        _payload(_client(), model="seedance-2.6-flash", image=IMAGE, duration=45, workflow="r2v")
    except CapabilityError as exc:
        assert "between 4 and 30" in str(exc)
    else:
        raise AssertionError("expected CapabilityError for duration 45 on seedance-2.6-flash")
    try:
        _payload(_client(), model="magi-2", image=IMAGE, duration="five", workflow="r2v")
    except CapabilityError as exc:
        assert "number" in str(exc)
    else:
        raise AssertionError("expected CapabilityError for a non-numeric duration")


def test_kling40_params_validated_per_its_schema() -> None:
    # resolution: 720p/1080p only
    body = _payload(_client(), model="kling-4.0", image=IMAGE, resolution="1080p", workflow="r2v")
    assert body["input"]["resolution"] == "1080p"
    try:
        _payload(_client(), model="kling-4.0", image=IMAGE, resolution="480p", workflow="r2v")
    except CapabilityError as exc:
        assert "720p" in str(exc)
    else:
        raise AssertionError("expected CapabilityError for 480p on kling-4.0")
    # aspect_ratio: 16:9/9:16/1:1 only
    try:
        _payload(_client(), model="kling-4.0", image=IMAGE, aspect_ratio="4:3", workflow="r2v")
    except CapabilityError as exc:
        assert "aspect_ratio" in str(exc)
    else:
        raise AssertionError("expected CapabilityError for 4:3 on kling-4.0")
    # duration: 3-30; the 3 s floor is below every other reference model's
    try:
        _payload(_client(), model="kling-4.0", image=IMAGE, duration=2, workflow="r2v")
    except CapabilityError as exc:
        assert "between 3 and 30" in str(exc)
    else:
        raise AssertionError("expected CapabilityError for duration 2 on kling-4.0")


def test_kling40_drops_audio_references() -> None:
    # no audio-reference fields: dropping preserves the call (the song is
    # re-muxed downstream); the payload must carry no audios at all
    body = _payload(_client(), model="kling-4.0", image=IMAGE, audios=[SOUND, SOUND], workflow="r2v")
    assert "audios" not in body["input"]
    assert body["input"]["images"] == [IMAGE]


def test_kling40_single_clip_uses_video_field_not_array() -> None:
    # the model's wire schema takes the singular `video` field, no `videos`
    body = _payload(_client(), model="kling-4.0", image=IMAGE, video=CLIP, workflow="r2v")
    assert body["input"]["video"] == CLIP
    assert "videos" not in body["input"]
    try:
        _payload(_client(), model="kling-4.0", image=IMAGE, videos=[CLIP, CLIP], workflow="r2v")
    except CapabilityError as exc:
        assert "at most 1 reference videos" in str(exc)
    else:
        raise AssertionError("expected CapabilityError for 2 clips on kling-4.0")


def test_generate_audio_dropped_on_kling40() -> None:
    # story seasons request generate_audio; kling always generates native
    # audio and takes no such field, so the adapter drops it
    body = _payload(_client(), model="kling-4.0", image=IMAGE, generate_audio=True, workflow="r2v")
    assert "generate_audio" not in body["input"]
