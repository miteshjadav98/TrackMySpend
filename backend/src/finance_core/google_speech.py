"""Google Cloud Speech-to-Text V2 synchronous recognition using ADC."""

from __future__ import annotations

import asyncio
import base64
import re

import httpx
from google.auth.exceptions import GoogleAuthError
from pydantic import BaseModel, ValidationError

from finance_core.errors import ServiceUnavailableError, ValidationFailedError
from finance_core.google_adc import GoogleAdc
from finance_core.speech import (
    PCM_SAMPLE_RATE,
    SpeechAudio,
    SpeechInputLanguage,
    SpeechLanguage,
    SpeechResult,
)

_SUPPORTED_LANGUAGES: dict[str, SpeechLanguage] = {"en": "en-IN", "hi": "hi-IN", "gu": "gu-IN"}


class _Alternative(BaseModel):
    transcript: str


class _RecognitionResult(BaseModel):
    alternatives: list[_Alternative]
    languageCode: str | None = None


class _RecognitionResponse(BaseModel):
    results: list[_RecognitionResult] = []


# Chirp sometimes writes spoken Gujarati phonetically in Devanagari. Match whole
# words, including their vowel marks. Common Hindi words like खर्च are not evidence.
_GUJARATI_CUES = frozenset(
    [
        "माटे",
        "केटलो",
        "केटला",
        "केटली",
        "केटलु",
        "केटलुं",
        "बतावो",
        "चुकव्या",
        "आप्या",
        "कर्यो",
        "थयो",
        "थया",
        "छे",
        "छुं",
    ]
)


def _gujarati_script(text: str) -> bool:
    gu = sum(c.isalpha() and "\u0a80" <= c <= "\u0aff" for c in text)
    hi = sum(c.isalpha() and "\u0900" <= c <= "\u097f" for c in text)
    return gu > hi


def _needs_gujarati_pass(result: _RecognitionResponse) -> bool:
    for segment in result.results:
        code = (segment.languageCode or "").casefold().partition("-")[0]
        if code not in {"hi", "mr"} or not segment.alternatives:
            continue
        text = segment.alternatives[0].transcript
        if not _gujarati_script(text) and _GUJARATI_CUES.intersection(
            re.findall(r"[\u0900-\u0963]+", text)
        ):
            return True
    return False


class GoogleSpeechTranscriber:
    """Recognizes LINEAR16 audio through an implicit, location-scoped recognizer."""

    def __init__(self, *, project: str, location: str, model: str, timeout_seconds: float) -> None:
        self._url = (
            f"https://{location}-speech.googleapis.com/v2/projects/{project}"
            f"/locations/{location}/recognizers/_:recognize"
        )
        self._model = model
        self._timeout_seconds = timeout_seconds
        self._auth = GoogleAdc()

    def _headers(self) -> dict[str, str]:
        return self._auth.headers(self._url)

    async def transcribe(self, audio: SpeechAudio, language: SpeechInputLanguage) -> SpeechResult:
        config = {
            "explicitDecodingConfig": {
                "encoding": "LINEAR16",
                "sampleRateHertz": PCM_SAMPLE_RATE,
                "audioChannelCount": 1,
            },
            "languageCodes": [language],
            "model": self._model,
            "features": {"enableAutomaticPunctuation": True},
        }
        payload = {
            "config": config,
            "content": base64.b64encode(audio.pcm).decode("ascii"),
        }
        try:
            async with asyncio.timeout(self._timeout_seconds):
                headers = await asyncio.to_thread(self._headers)
                async with httpx.AsyncClient(timeout=self._timeout_seconds) as client:

                    async def recognize() -> _RecognitionResponse:
                        response = await client.post(self._url, headers=headers, json=payload)
                        if response.status_code == 429:
                            raise ServiceUnavailableError(
                                "Voice is busy. Wait a moment and retry.", code="voice_quota"
                            )
                        response.raise_for_status()
                        return _RecognitionResponse.model_validate_json(response.content)

                    result = await recognize()
                    if language == "auto" and _needs_gujarati_pass(result):
                        # Re-decode the original audio once. Relabelling Hindi text would
                        # still cause chat and read-aloud to answer in Hindi.
                        config["languageCodes"] = ["gu-IN"]
                        result = await recognize()
                        language = "gu-IN"
        except (TimeoutError, httpx.TimeoutException):
            raise ServiceUnavailableError(
                "Transcription timed out. Try again.", code="voice_timeout"
            ) from None
        except (GoogleAuthError, httpx.HTTPError, ValidationError):
            raise ServiceUnavailableError("Transcription is unavailable. Try again.") from None
        parts: list[str] = []
        language_weights: dict[SpeechLanguage, int] = {}
        for segment in result.results:
            text = segment.alternatives[0].transcript.strip() if segment.alternatives else ""
            if not text:
                continue
            parts.append(text)
            code = (segment.languageCode or "").casefold()
            if language == "auto":
                canonical = _SUPPORTED_LANGUAGES.get(code.partition("-")[0])
                if canonical == "hi-IN" and _gujarati_script(text):
                    canonical = "gu-IN"
                if canonical is None:
                    raise ValidationFailedError(
                        "Select the recording language and try again.", code="voice_language"
                    )
                language_weights[canonical] = language_weights.get(canonical, 0) + len(text)
            elif code and code != language.casefold():
                raise ServiceUnavailableError("Transcription is unavailable. Try again.")
        if not parts:
            raise ValidationFailedError(
                "No speech was recognised. Record again.", code="voice_empty"
            )
        transcript = " ".join(parts)
        if language == "auto":
            detected = max(language_weights, key=lambda code: language_weights[code])
            return SpeechResult(transcript, detected)
        return SpeechResult(transcript, language)
