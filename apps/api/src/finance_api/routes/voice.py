"""Authenticate and bound transient transcription and spoken replies."""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from collections.abc import Coroutine
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import Field
from starlette.requests import ClientDisconnect

from finance_api.container import AppContainer
from finance_api.deps import ClientInfoDep, ContainerDep, PrincipalDep, RequestIdDep
from finance_api.voice_upload import read_voice_upload
from finance_core.agents.reply_language import detect_reply_language, stored_reply_language
from finance_core.conversations.service import ConversationService
from finance_core.errors import (
    DomainError,
    NotFoundError,
    PayloadTooLargeError,
    ServiceUnavailableError,
    ValidationFailedError,
)
from finance_core.schemas import ApiModel
from finance_core.speech import (
    MAX_AUDIO_BYTES,
    MAX_AUDIO_SECONDS,
    MAX_SPEECH_TEXT_BYTES,
    MAX_SPEECH_TEXT_CHARS,
    SPEECH_LANGUAGES,
    SPEECH_OUTPUT_LANGUAGES,
    SpeechInputLanguage,
    SpeechLanguage,
    SpeechResult,
    SpeechTranscriber,
    decode_audio,
)
from finance_core.users.service import UserService

router = APIRouter(prefix="/api/v1/voice", tags=["voice"])
logger = logging.getLogger(__name__)
_MAX_TRANSCRIPT_CHARS = 2000


class VoiceConfig(ApiModel):
    """Whether the authenticated chat should offer recording or spoken replies."""

    enabled: bool
    speech_output_enabled: bool


class VoiceTranscription(ApiModel):
    """Editable text and bounded metadata for a single recording."""

    transcript: str = Field(min_length=1, max_length=_MAX_TRANSCRIPT_CHARS, repr=False)
    language: SpeechLanguage
    duration_ms: int = Field(ge=1, le=MAX_AUDIO_SECONDS * 1000)
    request_id: str


@router.get("/config")
async def voice_config(_: PrincipalDep, container: ContainerDep) -> VoiceConfig:
    return VoiceConfig(
        enabled=container.speech_transcriber is not None,
        speech_output_enabled=container.speech_synthesizer is not None,
    )


async def _limit_voice(
    container: AppContainer,
    user_id: uuid.UUID,
    ip_address: str | None,
    *,
    scope: str,
) -> None:
    settings = container.settings
    user = str(user_id)
    ip = ip_address or "unknown"
    limits = (
        ("user-minute", user, settings.rate_limit_voice_per_user_per_minute, 60),
        ("user-day", user, settings.rate_limit_voice_per_user_per_day, 86400),
        ("ip-minute", ip, settings.rate_limit_voice_per_ip_per_minute, 60),
        ("ip-day", ip, settings.rate_limit_voice_per_ip_per_day, 86400),
    )
    for label, identifier, limit, window in limits:
        await container.rate_limiter.hit(
            f"{scope}-{label}", identifier, limit=limit, window_seconds=window, fail_closed=True
        )


async def _recognize(
    transcriber: SpeechTranscriber,
    data: bytes,
    mime: bytes,
    language: SpeechInputLanguage,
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
    # Only run after the body has been read or for bodyless requests.
    while (await request.receive())["type"] != "http.disconnect":
        pass


async def _while_connected[T](request: Request, operation: Coroutine[Any, Any, T]) -> T:
    work = asyncio.create_task(operation)
    disconnected = asyncio.create_task(_wait_until_disconnected(request))
    try:
        done, _ = await asyncio.wait((work, disconnected), return_when=asyncio.FIRST_COMPLETED)
        if disconnected in done:
            raise ClientDisconnect()
        return work.result()
    finally:
        for task in (work, disconnected):
            task.cancel()
        await asyncio.gather(work, disconnected, return_exceptions=True)


async def _cancel_on_disconnect(
    request: Request,
    transcriber: SpeechTranscriber,
    metrics: dict[str, str | int | float],
) -> tuple[SpeechResult, int]:
    data, mime, language = await read_voice_upload(request)
    return await _while_connected(request, _recognize(transcriber, data, mime, language, metrics))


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

    metrics: dict[str, str | int | float] = {"outcome": "internal_error"}
    try:
        await _limit_voice(container, principal.user_id, client.ip_address, scope="voice")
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


async def _spoken_reply(
    container: AppContainer, user_id: uuid.UUID, message_id: uuid.UUID
) -> tuple[str, SpeechLanguage]:
    async with container.session_factory() as session:
        conversations = ConversationService(session, clock=container.clock)
        message = await conversations.completed_assistant_message(user_id, message_id)
        text = message.content
        if len(text) > MAX_SPEECH_TEXT_CHARS or len(text.encode("utf-8")) > MAX_SPEECH_TEXT_BYTES:
            raise PayloadTooLargeError(
                "This reply is too long to play aloud.", code="speech_output_too_long"
            )
        if not text.strip():
            raise NotFoundError("Assistant reply not found.")
        language = stored_reply_language(message.meta) or detect_reply_language(text)
        if language is None:
            language = (await UserService(session).context(user_id)).assistant_language
    return text, SPEECH_OUTPUT_LANGUAGES[language]


@router.post(
    "/messages/{message_id}/speech",
    response_class=Response,
    responses={
        200: {
            "description": "The saved assistant reply as MPEG audio.",
            "content": {"audio/mpeg": {"schema": {"type": "string", "format": "binary"}}},
        }
    },
)
async def speak_message(
    request: Request,
    message_id: uuid.UUID,
    principal: PrincipalDep,
    container: ContainerDep,
    client: ClientInfoDep,
) -> Response:
    synthesizer = container.speech_synthesizer
    if synthesizer is None:
        raise NotFoundError("Spoken replies are disabled.", code="speech_output_disabled")

    metrics: dict[str, str | int | float] = {"outcome": "internal_error"}
    try:
        text, language = await _spoken_reply(container, principal.user_id, message_id)
        metrics.update(characterCount=len(text), language=language)
        await _limit_voice(container, principal.user_id, client.ip_address, scope="voice-output")
        started = time.perf_counter()
        try:
            audio = await _while_connected(request, synthesizer.synthesize(text, language))
        finally:
            metrics["providerDurationMs"] = round((time.perf_counter() - started) * 1000, 1)
        if not audio or len(audio) > MAX_AUDIO_BYTES:
            raise ServiceUnavailableError(
                "Spoken replies are unavailable. Try again.", code="speech_output_unavailable"
            )
        metrics.update(outcome="success", audioBytes=len(audio))
        return Response(
            audio,
            media_type="audio/mpeg",
            headers={"Cache-Control": "private, no-store", "Content-Language": language},
        )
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
        logger.info("voice synthesis", extra=metrics)
