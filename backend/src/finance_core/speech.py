"""Bounded audio decoding and provider-neutral interfaces for voice."""

from __future__ import annotations

import asyncio
from contextlib import suppress
from dataclasses import dataclass, field
from typing import Literal, Protocol

from finance_core.errors import PayloadTooLargeError, ServiceUnavailableError, ValidationFailedError
from finance_core.users.context import AssistantLanguage

MAX_AUDIO_BYTES = 8_000_000
MAX_SPEECH_TEXT_CHARS = 2_000
MAX_SPEECH_TEXT_BYTES = 5_000
MAX_AUDIO_SECONDS = 45
PCM_SAMPLE_RATE = 16_000
_PCM_BYTES_PER_SECOND = PCM_SAMPLE_RATE * 2  # mono, 16-bit
_DECODE_TIMEOUT_SECONDS = 5

SpeechLanguage = Literal["en-IN", "hi-IN", "gu-IN"]
SpeechInputLanguage = Literal["en-IN", "hi-IN", "gu-IN", "auto"]
SPEECH_OUTPUT_LANGUAGES: dict[AssistantLanguage, SpeechLanguage] = {
    "english": "en-IN",
    "hinglish": "hi-IN",
    "gujarati": "gu-IN",
}
SPEECH_LANGUAGES: dict[str, SpeechInputLanguage] = {
    name: code for name, code in SPEECH_OUTPUT_LANGUAGES.items()
}
SPEECH_LANGUAGES["auto"] = "auto"


@dataclass(frozen=True)
class SpeechAudio:
    """Decoded mono LINEAR16 samples and the measured recording duration."""

    pcm: bytes = field(repr=False)
    duration_ms: int


@dataclass(frozen=True)
class SpeechResult:
    """Plain text to review in the composer, with a validated language code."""

    transcript: str = field(repr=False)
    language: SpeechLanguage


class SpeechTranscriber(Protocol):
    """Recognizes one short clip with a selected or detected language."""

    async def transcribe(
        self, audio: SpeechAudio, language: SpeechInputLanguage
    ) -> SpeechResult: ...


class SpeechSynthesizer(Protocol):
    """Generate an MP3 from one saved reply."""

    async def synthesize(self, text: str, language: SpeechLanguage) -> bytes: ...


def audio_too_large() -> PayloadTooLargeError:
    return PayloadTooLargeError(
        "Record a shorter clip (up to 45 seconds and 8 MB).", code="voice_limit"
    )


def invalid_audio() -> ValidationFailedError:
    return ValidationFailedError("Record a new clip in this browser.", code="voice_audio")


def _audio_format(data: bytes, mime: bytes) -> tuple[str, str]:
    if mime == b"audio/webm" and data.startswith(b"\x1a\x45\xdf\xa3"):
        if b"\x42\x82\x84webm" in data[:256]:
            return "matroska", "opus"
    elif mime == b"audio/ogg" and data.startswith(b"OggS") and b"OpusHead" in data[:256]:
        return "ogg", "opus"
    elif mime == b"audio/mp4" and data[4:8] == b"ftyp":
        return "mov", "aac"
    raise invalid_audio()


async def decode_audio(data: bytes, mime: bytes) -> SpeechAudio:
    """Check the payload and measure samples even when recording headers omit duration."""
    if len(data) > MAX_AUDIO_BYTES:
        raise audio_too_large()
    demuxer, decoder = _audio_format(data, mime)
    try:
        # Restrict formats and protocols, ignore metadata and bound both decoded output and time.
        process = await asyncio.create_subprocess_exec(
            "ffmpeg",
            "-nostdin",
            "-loglevel",
            "quiet",
            "-xerror",
            "-max_alloc",
            "16777216",
            "-protocol_whitelist",
            "pipe",
            "-f",
            demuxer,
            "-c:a",
            decoder,
            "-threads",
            "1",
            "-i",
            "pipe:0",
            "-map",
            "0:a:0",
            "-af",
            "asetpts=N/SR/TB",
            "-t",
            str(MAX_AUDIO_SECONDS + 1),
            "-ac",
            "1",
            "-ar",
            str(PCM_SAMPLE_RATE),
            "-f",
            "s16le",
            "pipe:1",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
    except OSError:
        raise ServiceUnavailableError("Recording is unavailable right now.") from None

    communication = asyncio.create_task(process.communicate(data))
    try:
        pcm, _ = await asyncio.wait_for(asyncio.shield(communication), _DECODE_TIMEOUT_SECONDS)
    except TimeoutError:
        raise invalid_audio() from None
    finally:
        if not communication.done():
            with suppress(ProcessLookupError):
                process.kill()
            await asyncio.gather(communication, return_exceptions=True)
    if process.returncode or not pcm:
        raise invalid_audio()
    if len(pcm) > MAX_AUDIO_SECONDS * _PCM_BYTES_PER_SECOND:
        raise audio_too_large()
    return SpeechAudio(pcm, (len(pcm) * 1000 + _PCM_BYTES_PER_SECOND - 1) // _PCM_BYTES_PER_SECOND)
