"""Authenticate and bound one transient speech transcription request."""

from __future__ import annotations

import asyncio
import logging
import time

from fastapi import APIRouter, HTTPException, Request
from pydantic import Field
from starlette.requests import ClientDisconnect

from finance_api.deps import ClientInfoDep, ContainerDep, PrincipalDep, RequestIdDep
from finance_api.voice_upload import read_voice_upload
from finance_core.errors import DomainError, NotFoundError, ValidationFailedError
from finance_core.schemas import ApiModel
from finance_core.speech import (
    MAX_AUDIO_SECONDS,
    SPEECH_LANGUAGES,
    SpeechLanguage,
    SpeechResult,
    SpeechTranscriber,
    decode_audio,
)

router = APIRouter(prefix="/api/v1/voice", tags=["voice"])
logger = logging.getLogger(__name__)
_MAX_TRANSCRIPT_CHARS = 2000


class VoiceConfig(ApiModel):
    """Whether the authenticated chat should offer voice input."""

    enabled: bool


class VoiceTranscription(ApiModel):
    """Editable text and bounded metadata for a single recording."""

    transcript: str = Field(min_length=1, max_length=_MAX_TRANSCRIPT_CHARS, repr=False)
    language: SpeechLanguage
    duration_ms: int = Field(ge=1, le=MAX_AUDIO_SECONDS * 1000)
    request_id: str


@router.get("/config")
async def voice_config(_: PrincipalDep, container: ContainerDep) -> VoiceConfig:
    return VoiceConfig(enabled=container.speech_transcriber is not None)


async def _recognize(
    transcriber: SpeechTranscriber,
    data: bytes,
    mime: bytes,
    language: SpeechLanguage,
    metrics: dict[str, str | int | float],
) -> tuple[SpeechResult, int]:
    metrics.update(audioBytes=len(data), language=language)
    audio = await decode_audio(data, mime)
    del data
    metrics["audioDurationMs"] = audio.duration_ms
    started = time.perf_counter()
    try:
        result = await transcriber.transcribe(audio, language)
    finally:
        metrics["providerDurationMs"] = round((time.perf_counter() - started) * 1000, 1)
    transcript = result.transcript.strip()
    if not transcript:
        raise ValidationFailedError("No speech was recognised. Record again.", code="voice_empty")
    if len(transcript.encode("utf-16-le")) > _MAX_TRANSCRIPT_CHARS * 2:
        raise ValidationFailedError("Record a shorter message.", code="voice_limit")
    return SpeechResult(transcript, result.language), audio.duration_ms


async def _wait_until_disconnected(request: Request) -> None:
    # Only run once the body has been read, so there is one reader of ASGI receive.
    while (await request.receive())["type"] != "http.disconnect":
        pass


async def _cancel_on_disconnect(
    request: Request,
    transcriber: SpeechTranscriber,
    metrics: dict[str, str | int | float],
) -> tuple[SpeechResult, int]:
    data, mime, language = await read_voice_upload(request)
    recognition = asyncio.create_task(_recognize(transcriber, data, mime, language, metrics))
    del data
    disconnected = asyncio.create_task(_wait_until_disconnected(request))
    try:
        done, _ = await asyncio.wait(
            (recognition, disconnected), return_when=asyncio.FIRST_COMPLETED
        )
        if disconnected in done:
            raise ClientDisconnect()
        return recognition.result()
    finally:
        for task in (recognition, disconnected):
            task.cancel()
        await asyncio.gather(recognition, disconnected, return_exceptions=True)


@router.post(
    "/transcriptions",
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "multipart/form-data": {
                    "schema": {
                        "type": "object",
                        "required": ["audio", "language"],
                        "properties": {
                            "audio": {"type": "string", "format": "binary"},
                            "language": {"type": "string", "enum": list(SPEECH_LANGUAGES)},
                        },
                    }
                }
            },
        }
    },
)
async def transcribe(
    request: Request,
    principal: PrincipalDep,
    container: ContainerDep,
    client: ClientInfoDep,
    request_id: RequestIdDep,
) -> VoiceTranscription:
    transcriber = container.speech_transcriber
    if transcriber is None:
        raise NotFoundError("Voice is disabled.", code="voice_disabled")

    settings = container.settings
    user = str(principal.user_id)
    ip = client.ip_address or "unknown"
    limits = (
        ("voice-user-minute", user, settings.rate_limit_voice_per_user_per_minute, 60),
        ("voice-user-day", user, settings.rate_limit_voice_per_user_per_day, 86400),
        ("voice-ip-minute", ip, settings.rate_limit_voice_per_ip_per_minute, 60),
        ("voice-ip-day", ip, settings.rate_limit_voice_per_ip_per_day, 86400),
    )
    metrics: dict[str, str | int | float] = {"outcome": "internal_error"}
    try:
        for scope, identifier, limit, window in limits:
            await container.rate_limiter.hit(
                scope, identifier, limit=limit, window_seconds=window, fail_closed=True
            )
        result, duration_ms = await _cancel_on_disconnect(request, transcriber, metrics)
        response = VoiceTranscription(
            transcript=result.transcript,
            language=result.language,
            duration_ms=duration_ms,
            request_id=request_id or "",
        )
        metrics["outcome"] = "success"
        return response
    except DomainError as exc:
        metrics["outcome"] = exc.code
        raise
    except ClientDisconnect:
        metrics["outcome"] = "cancelled"
        raise HTTPException(status_code=499, detail="Client disconnected.") from None
    except asyncio.CancelledError:
        metrics["outcome"] = "cancelled"
        raise
    finally:
        logger.info("voice transcription", extra=metrics)
