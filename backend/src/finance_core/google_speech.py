"""Google Cloud Speech-to-Text V2 synchronous recognition using ADC."""

from __future__ import annotations

import asyncio
import base64
from threading import Lock
from typing import Any

import google.auth
import httpx
from google.auth.credentials import Credentials
from google.auth.exceptions import GoogleAuthError
from google.auth.transport import Response as GoogleAuthResponse
from google.auth.transport.requests import Request as GoogleAuthRequest
from pydantic import BaseModel, ValidationError

from finance_core.errors import ServiceUnavailableError, ValidationFailedError
from finance_core.speech import PCM_SAMPLE_RATE, SpeechAudio, SpeechLanguage, SpeechResult

_CLOUD_SCOPE = "https://www.googleapis.com/auth/cloud-platform"


class _BoundedAuthRequest(GoogleAuthRequest):
    def __call__(self, *args: Any, **kwargs: Any) -> GoogleAuthResponse:
        kwargs["timeout"] = 5
        return super().__call__(*args, **kwargs)  # type: ignore[no-untyped-call, no-any-return]


class _Alternative(BaseModel):
    transcript: str


class _RecognitionResult(BaseModel):
    alternatives: list[_Alternative]
    languageCode: str | None = None


class _RecognitionResponse(BaseModel):
    results: list[_RecognitionResult] = []


class GoogleSpeechTranscriber:
    """Recognizes LINEAR16 audio through an implicit, location-scoped recognizer."""

    def __init__(self, *, project: str, location: str, model: str, timeout_seconds: float) -> None:
        self._url = (
            f"https://{location}-speech.googleapis.com/v2/projects/{project}"
            f"/locations/{location}/recognizers/_:recognize"
        )
        self._model = model
        self._timeout_seconds = timeout_seconds
        self._credentials: Credentials | None = None
        self._auth_lock = Lock()

    def _headers(self) -> dict[str, str]:
        # ADC discovery/refresh is blocking. Serialize it and keep all audio off the worker thread.
        with self._auth_lock:
            headers: dict[str, str] = {}
            auth_request = _BoundedAuthRequest()
            try:
                if self._credentials is None:
                    self._credentials, _ = google.auth.default(
                        scopes=[_CLOUD_SCOPE], request=auth_request
                    )
                self._credentials.before_request(  # type: ignore[no-untyped-call]
                    auth_request, "POST", self._url, headers
                )
            finally:
                auth_request.session.close()
            return headers

    async def transcribe(self, audio: SpeechAudio, language: SpeechLanguage) -> SpeechResult:
        payload = {
            "config": {
                "explicitDecodingConfig": {
                    "encoding": "LINEAR16",
                    "sampleRateHertz": PCM_SAMPLE_RATE,
                    "audioChannelCount": 1,
                },
                "languageCodes": [language],
                "model": self._model,
                "features": {"enableAutomaticPunctuation": True},
            },
            "content": base64.b64encode(audio.pcm).decode("ascii"),
        }
        try:
            async with asyncio.timeout(self._timeout_seconds):
                headers = await asyncio.to_thread(self._headers)
                async with httpx.AsyncClient(timeout=self._timeout_seconds) as client:
                    response = await client.post(self._url, headers=headers, json=payload)
                if response.status_code == 429:
                    raise ServiceUnavailableError(
                        "Voice is busy. Wait a moment and retry.", code="voice_quota"
                    )
                response.raise_for_status()
                result = _RecognitionResponse.model_validate_json(response.content)
        except (TimeoutError, httpx.TimeoutException):
            raise ServiceUnavailableError(
                "Transcription timed out. Try again.", code="voice_timeout"
            ) from None
        except (GoogleAuthError, httpx.HTTPError, ValidationError):
            raise ServiceUnavailableError("Transcription is unavailable. Try again.") from None
        for segment in result.results:
            if segment.languageCode and segment.languageCode.casefold() != language.casefold():
                raise ServiceUnavailableError("Transcription is unavailable. Try again.")
        transcript = " ".join(
            segment.alternatives[0].transcript.strip()
            for segment in result.results
            if segment.alternatives
        ).strip()
        if not transcript:
            raise ValidationFailedError(
                "No speech was recognised. Record again.", code="voice_empty"
            )
        return SpeechResult(transcript, language)
