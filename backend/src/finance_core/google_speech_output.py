"""Google Cloud Text-to-Speech v1 with supported Standard voices and bounded output."""

from __future__ import annotations

import asyncio
import base64
import binascii

import httpx
from google.auth.exceptions import GoogleAuthError
from pydantic import BaseModel, ValidationError

from finance_core.errors import ServiceUnavailableError
from finance_core.google_adc import GoogleAdc
from finance_core.speech import MAX_AUDIO_BYTES, SpeechLanguage

_URL = "https://texttospeech.googleapis.com/v1/text:synthesize"
_VOICES: dict[SpeechLanguage, str] = {
    "en-IN": "en-IN-Standard-A",
    "hi-IN": "hi-IN-Standard-A",
    "gu-IN": "gu-IN-Standard-A",
}
_MAX_RESPONSE_BYTES = ((MAX_AUDIO_BYTES + 2) // 3) * 4 + 1024


class _SynthesisResponse(BaseModel):
    audioContent: str


def _unavailable() -> ServiceUnavailableError:
    return ServiceUnavailableError(
        "Spoken replies are unavailable. Try again.", code="speech_output_unavailable"
    )


async def _read_audio(response: httpx.Response) -> bytes:
    data = bytearray()
    async for chunk in response.aiter_bytes():
        if len(data) + len(chunk) > _MAX_RESPONSE_BYTES:
            raise _unavailable()
        data.extend(chunk)
    result = _SynthesisResponse.model_validate_json(data)
    audio = base64.b64decode(result.audioContent, validate=True)
    if len(audio) > MAX_AUDIO_BYTES or not (
        audio.startswith(b"ID3")
        or (len(audio) >= 2 and audio[0] == 0xFF and audio[1] & 0xE0 == 0xE0)
    ):
        raise _unavailable()
    return audio


class GoogleSpeechSynthesizer:
    """Request MP3 audio for the saved reply using the configured Google quota project."""

    def __init__(self, *, project: str, timeout_seconds: float) -> None:
        self._auth = GoogleAdc(quota_project=project)
        self._timeout_seconds = timeout_seconds

    async def synthesize(self, text: str, language: SpeechLanguage) -> bytes:
        payload = {
            "input": {"text": text},
            "voice": {"languageCode": language, "name": _VOICES[language]},
            "audioConfig": {"audioEncoding": "MP3"},
        }
        try:
            async with asyncio.timeout(self._timeout_seconds):
                headers = await asyncio.to_thread(self._auth.headers, _URL)
                async with (
                    httpx.AsyncClient(timeout=self._timeout_seconds) as client,
                    client.stream("POST", _URL, headers=headers, json=payload) as response,
                ):
                    if response.status_code == 429:
                        raise ServiceUnavailableError(
                            "Voice is busy. Wait a moment and retry.", code="voice_quota"
                        )
                    response.raise_for_status()
                    return await _read_audio(response)
        except (TimeoutError, httpx.TimeoutException):
            raise ServiceUnavailableError(
                "Spoken reply timed out. Try again.", code="voice_timeout"
            ) from None
        except (GoogleAuthError, httpx.HTTPError, ValidationError, binascii.Error):
            raise _unavailable() from None
