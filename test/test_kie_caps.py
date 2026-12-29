"""Unit tests for KIE reference-to-video param caps and payload layout (no network)."""

# Pytest assertions and protected-access testing are the file's purpose.
# pylint: disable=protected-access

from __future__ import annotations

from typing import Any

import pytest

from cli.core import CapabilityError
from cli.kie import Kie

IMAGE = "https://cdn.example.com/char.jpg"
SOUND = "https://cdn.example.com/beat.mp3"
VOCALS = "https://cdn.example.com/vocals.mp3"


def _body(
    model: str,
    *,
    image: Any = None,
    workflow: str | None = "reference-to-video",
    audios: list[str] | None = None,
    **kwargs: Any,
) -> dict[str, Any]:
    return Kie._body(  # pylint: disable=protected-access
        model,
        "p",
        image,
        None,
        workflow,
        kwargs,
        audios,
    )


def test_magi2_maps_image_and_validates_preset_case() -> None:
    body = _body("magi-2/reference-to-video", image=IMAGE, resolution="1080P", aspect_ratio="16:9")
    assert body["input"]["reference_image_urls"] == [IMAGE]
    # the app spells quality however the season config does; the model wants lowercase
    assert body["input"]["resolution"] == "1080p"
    assert body["input"]["aspect_ratio"] == "16:9"


def test_magi2_duration_floor_is_four_not_three() -> None:
    with pytest.raises(CapabilityError):
        _body("magi-2/reference-to-video", image=IMAGE, duration=3)
    body = _body("magi-2/reference-to-video", image=IMAGE, duration=30)
    assert body["input"]["duration"] == 30


def test_magi2_rejects_unknown_aspect_and_over_cap_images() -> None:
    with pytest.raises(CapabilityError):
        _body("magi-2/reference-to-video", image=IMAGE, aspect_ratio="4:5")
    with pytest.raises(CapabilityError):
        _body("magi-2/reference-to-video", image=[IMAGE] * 11)


def test_magi2_rejects_duration_auto() -> None:
    with pytest.raises(CapabilityError):
        _body("magi-2/reference-to-video", image=IMAGE, duration=-1)


def test_muse_keeps_ratio_field_and_rejects_aspect_ratio_spelling() -> None:
    body = _body("muse/video-2-0", image=IMAGE, aspect_ratio="16:9", duration=-1)
    assert body["input"]["ratio"] == "16:9"
    assert "aspect_ratio" not in body["input"]
    assert body["input"]["duration"] == -1
    with pytest.raises(CapabilityError):
        _body("muse/video-2-0", image=IMAGE, ratio="adaptive")


def test_muse_drops_generate_audio_field_it_lacks() -> None:
    body = _body("muse/video-2-0", image=IMAGE, generate_audio=True)
    assert "generate_audio" not in body["input"]


def test_pixverse_v7_named_references() -> None:
    body = _body(
        "pixverse-v7/reference-to-video",
        image=IMAGE,
        audios=[SOUND, VOCALS],
        quality="1080P",
        aspect_ratio="9:16",
        generate_audio_switch=True,
    )
    assert body["input"]["image_references"] == [{"image_url": IMAGE, "ref_name": "Image1"}]
    assert body["input"]["audio_references"] == [
        {"audio_url": SOUND, "ref_name": "Audio1"},
        {"audio_url": VOCALS, "ref_name": "Audio2"},
    ]
    # the app's `quality` preset is renamed for this model only; case is canonical
    assert body["input"]["quality"] == "1080p"
    assert body["input"]["generate_audio_switch"] is True


def test_pixverse_v7_drops_generate_audio_not_the_switch() -> None:
    body = _body("pixverse-v7/reference-to-video", image=IMAGE, generate_audio=True)
    assert "generate_audio" not in body["input"]


def test_kling40_uses_image_urls_and_voices() -> None:
    body = _body(
        "kling-4.0/reference-to-video",
        image=IMAGE,
        audios=[SOUND, VOCALS],
        aspect_ratio="9:16",
        duration=3,
        resolution="4K",
    )
    assert body["input"]["image_urls"] == [IMAGE]
    assert body["input"]["voices"] == [
        {"audio_url": SOUND, "name": "Voice1"},
        {"audio_url": VOCALS, "name": "Voice2"},
    ]
    assert body["input"]["aspect_ratio"] == "9:16"
    assert body["input"]["resolution"] == "4k"
    with pytest.raises(CapabilityError):
        _body("kling-4.0/reference-to-video", image=IMAGE, audios=[SOUND] * 4)


def test_kling40_keeps_aspect_ratio_field_not_ratio() -> None:
    body = _body("kling-4.0/reference-to-video", image=IMAGE, ratio="auto")
    assert body["input"]["aspect_ratio"] == "auto"
    assert "ratio" not in body["input"]


def test_kling40_drops_generate_audio() -> None:
    body = _body("kling-4.0/reference-to-video", image=IMAGE, generate_audio=True)
    assert "generate_audio" not in body["input"]


def test_happywan_uppercase_preset_and_adaptive_auto_value() -> None:
    body = _body("happywan/video", image=IMAGE, resolution="1080p", aspect_ratio="auto", duration=45)
    assert body["input"]["resolution"] == "1080P"
    assert body["input"]["aspect_ratio"] == "adaptive"
    with pytest.raises(CapabilityError):
        _body("happywan/video", image=IMAGE, duration=60)


def test_happywan_places_audios_as_reference_audio_urls() -> None:
    body = _body("happywan/video", image=IMAGE, audios=[SOUND])
    assert body["input"]["reference_audio_urls"] == [SOUND]


def test_happywan_prime_accepts_4k_and_uhd() -> None:
    body = _body("happywan/video-prime", image=IMAGE, resolution="4k", aspect_ratio="UHD")
    assert body["input"]["resolution"] == "4K"
    assert body["input"]["aspect_ratio"] == "UHD"


def test_unknown_model_keeps_legacy_passthrough() -> None:
    body = _body("some-unknown-model", image=IMAGE, audios=[SOUND], duration=999, aspect_ratio="3:7")
    assert body["input"]["audios"] == [SOUND]
    assert body["input"]["duration"] == 999
    assert body["input"]["aspect_ratio"] == "3:7"
