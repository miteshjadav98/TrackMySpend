"""Verify content checks and the Google request without sending audio to a live provider."""

from __future__ import annotations

import base64
import json
import shutil
import subprocess
from collections.abc import Callable

import httpx
import pytest

from finance_core.config import Settings
from finance_core.errors import PayloadTooLargeError, ServiceUnavailableError, ValidationFailedError
from finance_core.google_speech import GoogleSpeechTranscriber
from finance_core.speech import SpeechAudio, SpeechResult, decode_audio

FFMPEG = shutil.which("ffmpeg")


def _encode(format_: str, encoder: str, seconds: str, *options: str) -> bytes:
    assert FFMPEG
    return subprocess.run(  # noqa: S603 - only test fixture arguments
        [
            FFMPEG,
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=440:duration={seconds}",
            "-c:a",
            encoder,
            *options,
            "-f",
            format_,
            "pipe:1",
        ],
        check=True,
        capture_output=True,
    ).stdout


@pytest.mark.skipif(not FFMPEG, reason="FFmpeg is needed to exercise real browser audio formats")
@pytest.mark.parametrize(
    ("format_", "encoder", "options"),
    [
        ("webm", "libopus", ("-live", "1")),
        ("ogg", "libopus", ()),
        ("mp4", "aac", ("-movflags", "frag_keyframe+empty_moov+default_base_moof")),
    ],
)
async def test_browser_formats_decode_to_measured_mono_pcm(
    format_: str, encoder: str, options: tuple[str, ...]
) -> None:
    encoded = _encode(format_, encoder, "0.5", *options)
    decoded = await decode_audio(encoded, f"audio/{format_}".encode())
    assert 495 <= decoded.duration_ms <= 550
    assert 15_800 <= len(decoded.pcm) <= 17_600


@pytest.mark.skipif(not FFMPEG, reason="FFmpeg is needed to measure a real WebM stream")
async def test_stream_without_duration_metadata_cannot_exceed_45_seconds() -> None:
    allowed = _encode("webm", "libopus", "45", "-live", "1")
    assert (await decode_audio(allowed, b"audio/webm")).duration_ms == 45_000
    over = _encode("webm", "libopus", "45.1", "-live", "1")
    with pytest.raises(PayloadTooLargeError):
        await decode_audio(over, b"audio/webm")


@pytest.mark.parametrize(
    ("data", "mime"),
    [
        (b"OggS" + b"OpusHead", b"audio/webm"),
        (b"\x1a\x45\xdf\xa3\x42\x82\x88matroska", b"audio/webm"),
        (b"plain text", b"audio/mp4"),
        (b"RIFF" + b"WAVE", b"audio/wav"),
    ],
)
async def test_mime_must_match_an_allowed_container(data: bytes, mime: bytes) -> None:
    with pytest.raises(ValidationFailedError, match="Record a new clip"):
        await decode_audio(data, mime)


def test_cloud_configuration_is_validated_only_when_voice_is_enabled() -> None:
    assert not Settings(_env_file=None, gcp_project=None, voice_location="global").voice_enabled
    with pytest.raises(ValueError, match="GCP_PROJECT"):
        Settings(_env_file=None, voice_enabled=True, gcp_project=None)
    with pytest.raises(ValueError, match="VOICE_LOCATION"):
        Settings(
            _env_file=None, voice_enabled=True, gcp_project="test-project", voice_location="global"
        )


def _google(monkeypatch: pytest.MonkeyPatch, respond: Callable[[httpx.Request], httpx.Response]):
    client = GoogleSpeechTranscriber(
        project="test-project", location="eu", model="chirp_3", timeout_seconds=5
    )
    async_client = httpx.AsyncClient
    monkeypatch.setattr(client, "_headers", lambda: {"Authorization": "Bearer test-auth"})
    monkeypatch.setattr(
        "finance_core.google_speech.httpx.AsyncClient",
        lambda **kwargs: async_client(transport=httpx.MockTransport(respond), **kwargs),
    )
    return client


async def test_google_uses_the_single_selected_language_and_raw_pcm(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        assert request.url == (
            "https://eu-speech.googleapis.com/v2/projects/test-project/locations/eu/recognizers/_:recognize"
        )
        assert request.headers["authorization"] == "Bearer test-auth"
        payload = json.loads(request.content)
        assert payload["config"]["languageCodes"] == ["gu-IN"]
        assert payload["config"]["model"] == "chirp_3"
        assert payload["config"]["explicitDecodingConfig"] == {
            "encoding": "LINEAR16",
            "sampleRateHertz": 16_000,
            "audioChannelCount": 1,
        }
        assert base64.b64decode(payload["content"]) == b"synthetic-pcm"
        return httpx.Response(
            200,
            json={
                "results": [
                    {"languageCode": "gu-in", "alternatives": [{"transcript": "એકસો રૂપિયા"}]},
                    {"alternatives": [{"transcript": " ટ્રાન્સફર કરો. "}]},
                ]
            },
        )

    provider = _google(monkeypatch, respond)
    assert await provider.transcribe(SpeechAudio(b"synthetic-pcm", 50), "gu-IN") == SpeechResult(
        "એકસો રૂપિયા ટ્રાન્સફર કરો.", "gu-IN"
    )


@pytest.mark.parametrize(
    ("status", "body", "code"),
    [
        (429, {"error": "private-text"}, "voice_quota"),
        (403, {"error": "private-text"}, "service_unavailable"),
        (200, {"results": [{"alternatives": "private-text"}]}, "service_unavailable"),
        (200, {"results": []}, "voice_empty"),
    ],
)
async def test_google_errors_are_safe_and_actionable(
    monkeypatch: pytest.MonkeyPatch, status: int, body: dict, code: str
) -> None:
    provider = _google(monkeypatch, lambda _: httpx.Response(status, json=body))
    with pytest.raises((ServiceUnavailableError, ValidationFailedError)) as error:
        await provider.transcribe(SpeechAudio(b"synthetic-pcm", 50), "en-IN")
    assert error.value.code == code
    assert "private-text" not in str(error.value)


@pytest.mark.parametrize("language_code", ["gu", "gu-IN"])
async def test_auto_recording_preserves_gujarati_and_returns_detected_language(
    monkeypatch: pytest.MonkeyPatch,
    language_code: str,
) -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        assert json.loads(request.content)["config"]["languageCodes"] == ["auto"]
        return httpx.Response(
            200,
            json={
                "results": [
                    {"alternatives": []},
                    {
                        "languageCode": language_code,
                        "alternatives": [{"transcript": "આ મહિને કેટલો ખર્ચ થયો?"}],
                    },
                ]
            },
        )

    provider = _google(monkeypatch, respond)
    result = await provider.transcribe(SpeechAudio(b"synthetic-pcm", 50), "auto")
    assert result == SpeechResult("આ મહિને કેટલો ખર્ચ થયો?", "gu-IN")


async def test_auto_recording_rejects_unrecognized_language_metadata(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = _google(
        monkeypatch,
        lambda _: httpx.Response(
            200,
            json={
                "results": [
                    {"languageCode": "fr-FR", "alternatives": [{"transcript": "synthetic"}]}
                ]
            },
        ),
    )
    with pytest.raises(ValidationFailedError) as error:
        await provider.transcribe(SpeechAudio(b"synthetic-pcm", 50), "auto")
    assert error.value.code == "voice_language"


@pytest.mark.parametrize(
    ("label", "first", "calls", "expected"),
    [
        ("hi-IN", "आजे चा माटे ₹50 आप्या", ["auto", "gu-IN"], "gu-IN"),
        ("mr", "₹500 पेट्रोल माटे", ["auto", "gu-IN"], "gu-IN"),
        ("hi", "मारा खर्च केटला छे?", ["auto", "gu-IN"], "gu-IN"),
        ("hi", "આ મહિને કેટલો ખર્ચ થયો?", ["auto"], "gu-IN"),
        ("hi-IN", "आज चाय के लिए ₹50 दिए", ["auto"], "hi-IN"),
        ("hi", "आज मैंने छह सौ रुपये खर्च किए", ["auto"], "hi-IN"),
    ],
)
async def test_auto_checks_gujarati_evidence_before_accepting_hindi(
    monkeypatch: pytest.MonkeyPatch, label: str, first: str, calls: list[str], expected: str
) -> None:
    seen = []
    corrected = "આજે ચા માટે ₹50 આપ્યા"

    def respond(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        assert base64.b64decode(payload["content"]) == b"same clip"
        seen.extend(payload["config"]["languageCodes"])
        code, text = (label, first) if len(seen) == 1 else ("gu-IN", corrected)
        return httpx.Response(
            200, json={"results": [{"languageCode": code, "alternatives": [{"transcript": text}]}]}
        )

    result = await _google(monkeypatch, respond).transcribe(SpeechAudio(b"same clip", 100), "auto")
    assert seen == calls
    assert result.language == expected
    assert result.transcript == (corrected if len(calls) == 2 else first)
