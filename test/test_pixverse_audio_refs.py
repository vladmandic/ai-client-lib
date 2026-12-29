"""Unit tests for PixVerse v7 fusion audio_references handling (no network)."""

from __future__ import annotations

from cli.core import CapabilityError
from cli.pixverse import Pixverse


def _client() -> Pixverse:
    return Pixverse(api_key="test-key")


def _build(client: Pixverse, kwargs: dict):
    return client._build(  # pylint: disable=protected-access
        model="v7",
        prompt="Use @character singing along with @sound .",
        image=None,
        video=None,
        workflow="reference-to-video",
        kwargs=kwargs,
        api_key="test-key",
        correlation_id="test-cid",
    )


def test_audio_media_id_passes_through() -> None:
    client = _client()
    _, body = _build(
        client,
        {
            "duration": 5,
            "image_references": [{"type": "subject", "ref_name": "character", "img_id": 11}],
            "audio_references": [{"audio_media_id": 22, "ref_name": "sound"}],
        },
    )

    assert body["audio_references"] == [{"audio_media_id": 22, "ref_name": "sound"}]
    assert body["image_references"] == [{"type": "subject", "ref_name": "character", "img_id": 11}]


def test_audio_url_is_uploaded_to_media_id(monkeypatch) -> None:
    client = _client()
    calls: list[str] = []

    def fake_upload_media_url(url: str, api_key: str | None = None, correlation_id=None) -> int:
        del api_key, correlation_id  # unused: the fake mirrors the adapter signature
        calls.append(url)
        return 99

    monkeypatch.setattr(client, "upload_media_url", fake_upload_media_url)
    _, body = _build(
        client,
        {
            "duration": 5,
            "image_references": [{"type": "subject", "ref_name": "character", "img_id": 11}],
            "audio_references": [{"audio_url": "https://cdn.example.com/seg.mp3", "ref_name": "sound"}],
        },
    )

    assert calls == ["https://cdn.example.com/seg.mp3"]
    assert body["audio_references"] == [{"audio_media_id": 99, "ref_name": "sound"}]
    assert "audio_url" not in body["audio_references"][0]


def test_audio_local_path_uses_file_upload(monkeypatch, tmp_path) -> None:
    client = _client()
    segment = tmp_path / "seg.mp3"
    segment.write_bytes(b"ID3-fake-audio")
    calls: list[str] = []

    def fake_upload_media_file(path, api_key=None, correlation_id=None) -> int:
        del api_key, correlation_id  # unused: the fake mirrors the adapter signature
        calls.append(path)
        return 77

    monkeypatch.setattr(client, "upload_media_file", fake_upload_media_file)
    _, body = _build(
        client,
        {
            "duration": 5,
            "image_references": [{"type": "subject", "ref_name": "character", "img_id": 11}],
            "audio_references": [{"audio_url": str(segment), "ref_name": "sound"}],
        },
    )

    assert calls == [str(segment)]
    assert body["audio_references"] == [{"audio_media_id": 77, "ref_name": "sound"}]


def test_audio_reference_missing_source_raises() -> None:
    client = _client()
    try:
        _build(
            client,
            {
                "duration": 5,
                "image_references": [{"type": "subject", "ref_name": "character", "img_id": 11}],
                "audio_references": [{"ref_name": "sound"}],
            },
        )
    except CapabilityError as exc:
        assert "audio_media_id or audio_url" in str(exc)
    else:
        raise AssertionError("expected CapabilityError for audio reference without source")


def test_empty_audio_reference_list_raises() -> None:
    client = _client()
    try:
        _build(
            client,
            {
                "duration": 5,
                "image_references": [{"type": "subject", "ref_name": "character", "img_id": 11}],
                "audio_references": [],
            },
        )
    except CapabilityError as exc:
        assert "non-empty" in str(exc)
    else:
        raise AssertionError("expected CapabilityError for empty audio_references")


def test_no_audio_references_omits_field() -> None:
    client = _client()
    _, body = _build(
        client,
        {
            "duration": 5,
            "image_references": [{"type": "subject", "ref_name": "character", "img_id": 11}],
        },
    )

    assert "audio_references" not in body
