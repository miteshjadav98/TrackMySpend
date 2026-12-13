"""Exercise the authenticated upload and cancellation path with a fake provider."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from starlette.requests import ClientDisconnect, Request
from starlette.types import Message

from finance_api.main import create_app
from finance_api.routes.voice import _cancel_on_disconnect
from finance_core.cache.redis import RedisUnavailableError
from finance_core.speech import (
    MAX_AUDIO_BYTES,
    SpeechAudio,
    SpeechInputLanguage,
    SpeechLanguage,
    SpeechResult,
)
from tests.conftest import make_settings, new_conversation, register, say

CONFIG = "/api/v1/voice/config"
ENDPOINT = "/api/v1/voice/transcriptions"
FAKE_AUDIO = b"synthetic clip bytes"
FAKE_TRANSCRIPT = "Transfer 350 rupees from HDFC to SBI."


class FakeSpeechTranscriber:
    """Supplies transcript text and lets a test simulate cancellation."""

    def __init__(self) -> None:
        self.calls: list[SpeechInputLanguage] = []
        self.wait_for_cancellation = False
        self.started = asyncio.Event()
        self.cancelled = asyncio.Event()

    async def transcribe(self, audio: SpeechAudio, language: SpeechInputLanguage) -> SpeechResult:
        assert audio.pcm == FAKE_AUDIO
        self.calls.append(language)
        self.started.set()
        if self.wait_for_cancellation:
            try:
                await asyncio.Future()
            finally:
                self.cancelled.set()
        return SpeechResult(FAKE_TRANSCRIPT, "gu-IN" if language == "auto" else language)


@pytest.fixture
async def voice(
    app: Any, clock: Any, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[tuple[httpx.AsyncClient, FakeSpeechTranscriber]]:
    provider = FakeSpeechTranscriber()

    async def decode(data: bytes, mime: bytes) -> SpeechAudio:
        assert data == FAKE_AUDIO and mime == b"audio/webm"
        return SpeechAudio(data, 1500)

    monkeypatch.setattr("finance_api.routes.voice.decode_audio", decode)
    application = create_app(
        make_settings(voice_enabled=True, gcp_project="test-project"),
        clock=clock,
        speech_transcriber=provider,
    )
    async with (
        application.router.lifespan_context(application),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=application),
            base_url="http://testserver",
            headers={"Origin": "http://localhost:3000"},
        ) as client,
    ):
        yield client, provider


def _clip(data: bytes = FAKE_AUDIO) -> dict[str, tuple[str, bytes, str]]:
    return {"audio": ("recording.webm", data, "audio/webm;codecs=opus")}


async def test_voice_requires_auth_and_disabled_app_can_still_use_chat(client: httpx.AsyncClient):
    speech = "/api/v1/voice/messages/01940000-0000-7000-8000-000000000010/speech"
    assert (await client.get(CONFIG)).status_code == 401
    assert (await client.post(ENDPOINT)).status_code == 401
    assert (await client.post(speech)).status_code == 401
    await register(client)
    assert (await client.get(CONFIG)).json() == {"enabled": False, "speechOutputEnabled": False}
    assert (await client.post(ENDPOINT)).status_code == 404
    assert (await client.post(speech)).status_code == 404
    assert (await client.get("/api/v1/conversations")).status_code == 200


@pytest.mark.parametrize(
    ("selection", "language"),
    [
        ("auto", "gu-IN"),
        ("english", "en-IN"),
        ("hinglish", "hi-IN"),
        ("gujarati", "gu-IN"),
    ],
)
async def test_upload_returns_only_reviewable_text_and_bounded_metadata(
    voice: tuple[httpx.AsyncClient, FakeSpeechTranscriber],
    caplog: pytest.LogCaptureFixture,
    selection: str,
    language: str,
) -> None:
    client, provider = voice
    await register(client)
    assert (await client.get(CONFIG)).json() == {"enabled": True, "speechOutputEnabled": False}
    logger = logging.getLogger("finance_api.routes.voice")
    logger.addHandler(caplog.handler)
    try:
        with caplog.at_level(logging.INFO, logger=logger.name):
            response = await client.post(
                ENDPOINT,
                files=_clip(),
                data={"language": selection},
                headers={"X-Request-ID": "voice-test"},
            )
    finally:
        logger.removeHandler(caplog.handler)
    assert response.status_code == 200, response.text
    assert response.json() == {
        "transcript": FAKE_TRANSCRIPT,
        "language": language,
        "durationMs": 1500,
        "requestId": "voice-test",
    }
    assert response.headers["cache-control"] == "no-store"
    assert provider.calls == ["auto" if selection == "auto" else language]
    assert (await client.get("/api/v1/conversations")).json()["items"] == []
    record = next(item for item in caplog.records if item.name == logger.name)
    assert record.__dict__["audioBytes"] == len(FAKE_AUDIO)
    assert record.__dict__["audioDurationMs"] == 1500
    assert record.__dict__["outcome"] == "success"
    assert FAKE_AUDIO.decode() not in repr(record.__dict__)
    assert FAKE_TRANSCRIPT not in repr(record.__dict__)


async def test_speech_reads_only_owned_saved_replies_in_their_turn_language(
    client: httpx.AsyncClient, clock: Any
) -> None:
    calls: list[tuple[str, SpeechLanguage]] = []
    audio = b"ID3 synthetic audio"

    class Synthesizer:
        async def synthesize(self, text: str, language: SpeechLanguage) -> bytes:
            calls.append((text, language))
            return audio

    await register(client)
    conversation = await new_conversation(client)
    turn = await say(client, conversation, "ગઈકાલે ₹350 dinner પર ખર્ચ કર્યા")
    reply = turn["assistantMessage"]
    user = turn["userMessage"]
    speech = f"/api/v1/voice/messages/{reply['id']}/speech"
    app = create_app(
        make_settings(voice_enabled=True, voice_output_enabled=True, gcp_project="test-project"),
        clock=clock,
        speech_synthesizer=Synthesizer(),
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
            headers={"Origin": "http://localhost:3000"},
        ) as requester,
    ):
        await register(requester)
        assert (await requester.get(CONFIG)).json()["speechOutputEnabled"] is True
        assert (await requester.post(speech)).status_code == 404
        assert calls == []

        requester.cookies = client.cookies
        assert (
            await requester.post(f"/api/v1/voice/messages/{user['id']}/speech")
        ).status_code == 404
        spoken = await requester.post(speech)
        assert spoken.status_code == 200, spoken.text
        assert spoken.content == audio
        assert spoken.headers["content-type"] == "audio/mpeg"
        assert spoken.headers["content-language"] == "gu-IN"
        assert spoken.headers["cache-control"] == "private, no-store"
        assert calls == [(reply["content"], "gu-IN")]


async def test_missing_truncated_duplicate_and_oversized_uploads_never_reach_provider(
    voice: tuple[httpx.AsyncClient, FakeSpeechTranscriber],
) -> None:
    client, provider = voice
    await register(client)
    missing = await client.post(ENDPOINT, files=_clip(), data={"language": "french"})
    assert missing.status_code == 422
    duplicate = await client.post(
        ENDPOINT,
        files=[*list(_clip().items()) * 2, ("language", (None, "english"))],
    )
    assert duplicate.status_code == 422
    body = client.build_request("POST", ENDPOINT, files=_clip(), data={"language": "english"})
    truncated = await client.post(
        ENDPOINT,
        content=(await body.aread())[:-8],
        headers={"Content-Type": body.headers["content-type"]},
    )
    assert truncated.status_code == 422
    large = await client.post(
        ENDPOINT, files=_clip(b"x" * (MAX_AUDIO_BYTES + 1)), data={"language": "english"}
    )
    assert large.status_code == 413
    assert not provider.calls


async def test_rate_limit_works_before_upload_and_provider_call(
    voice: tuple[httpx.AsyncClient, FakeSpeechTranscriber],
) -> None:
    client, provider = voice
    await register(client)
    for _ in range(4):
        assert (await client.post(ENDPOINT)).status_code == 422
    response = await client.post(ENDPOINT, files=_clip(), data={"language": "english"})
    assert response.status_code == 429
    assert int(response.headers["retry-after"]) > 0
    assert not provider.calls


async def test_redis_failure_closes_the_paid_endpoint_only(
    voice: tuple[httpx.AsyncClient, FakeSpeechTranscriber], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, provider = voice
    await register(client)

    async def fail(*args: Any, **kwargs: Any) -> Any:
        raise RedisUnavailableError("unavailable")

    monkeypatch.setattr("finance_core.cache.redis.RedisClient.eval", fail)
    assert (await client.post(ENDPOINT)).status_code == 503
    assert (await client.get("/api/v1/conversations")).status_code == 200
    assert not provider.calls


async def test_disconnect_cancels_provider_work(
    voice: tuple[httpx.AsyncClient, FakeSpeechTranscriber],
) -> None:
    client, provider = voice
    provider.wait_for_cancellation = True
    base = client.build_request("POST", ENDPOINT, files=_clip(), data={"language": "english"})
    body = await base.aread()
    messages = asyncio.Queue[Message]()
    # Split the header and payload across chunks as ASGI can in production.
    messages.put_nowait({"type": "http.request", "body": body[:60], "more_body": True})
    messages.put_nowait({"type": "http.request", "body": body[60:], "more_body": False})
    headers = [(name.lower(), value) for name, value in base.headers.raw]
    request = Request({"type": "http", "headers": headers}, receive=messages.get)
    recognition = asyncio.create_task(_cancel_on_disconnect(request, provider, {}))
    try:
        async with asyncio.timeout(2):
            await provider.started.wait()
            messages.put_nowait({"type": "http.disconnect"})
            with pytest.raises(ClientDisconnect):
                await recognition
            assert provider.cancelled.is_set()
    finally:
        recognition.cancel()
        await asyncio.gather(recognition, return_exceptions=True)
