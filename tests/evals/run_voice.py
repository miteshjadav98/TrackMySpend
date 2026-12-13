# ruff: noqa: T201
"""Score consented recordings of fabricated finance commands against exact fields."""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import time
from dataclasses import replace
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, ValidationError

from finance_core.agents.reply_language import detect_reply_language
from finance_core.config import Settings
from finance_core.errors import DomainError
from finance_core.google_speech import GoogleSpeechTranscriber
from finance_core.llm import build_llm_client
from finance_core.speech import MAX_AUDIO_BYTES, SPEECH_LANGUAGES, decode_audio
from finance_core.users.context import AssistantLanguage
from finance_core.workflows.reconcile import reconcile
from tests.evals.understanding_cases import check
from tests.unit.test_understanding_eval import ACCOUNTS, FRIENDS, TODAY, _request

_CASE_VERSION = "voice-v1"
_MIME = {".webm": b"audio/webm", ".ogg": b"audio/ogg", ".mp4": b"audio/mp4"}
_CASES: dict[str, tuple[AssistantLanguage, str, dict[str, str]]] = {
    "en-expense": (
        "english",
        "I spent three hundred fifty rupees on dinner from HDFC.",
        {
            "type": "expense",
            "amount": "350",
            "currency": "INR",
            "account": "HDFC",
        },
    ),
    "en-transfer": (
        "english",
        "I transferred twelve hundred rupees from SBI to Paytm.",
        {
            "type": "transfer",
            "amount": "1200",
            "currency": "INR",
            "account": "SBI",
            "to_account": "Paytm",
        },
    ),
    "hi-expense": (
        "hinglish",
        "आज एच डी एफ सी से dinner के लिए तीन सौ पचास रुपये खर्च किए।",
        {
            "type": "expense",
            "amount": "350",
            "currency": "INR",
            "account": "HDFC",
        },
    ),
    "hi-transfer": (
        "hinglish",
        "एस बी आई से पेटीएम में बारह सौ रुपये transfer किए।",
        {
            "type": "transfer",
            "amount": "1200",
            "currency": "INR",
            "account": "SBI",
            "to_account": "Paytm",
        },
    ),
    "gu-expense": (
        "gujarati",
        "આજે એચ ડી એફ સીમાંથી જમવા માટે ત્રણસો પચાસ રૂપિયા ખર્ચ્યા.",
        {
            "type": "expense",
            "amount": "350",
            "currency": "INR",
            "account": "HDFC",
        },
    ),
    "gu-transfer": (
        "gujarati",
        "એસ બી આઈમાંથી પેટીએમમાં બારસો રૂપિયા ટ્રાન્સફર કર્યા.",
        {
            "type": "transfer",
            "amount": "1200",
            "currency": "INR",
            "account": "SBI",
            "to_account": "Paytm",
        },
    ),
}


class Fixture(BaseModel):
    """Manifest metadata uses pseudonymous speaker IDs and synthetic commands."""

    case: str
    speaker: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,24}$")
    condition: Literal["clean", "moderate"]
    audio: Path
    consented: Literal[True]


class Manifest(BaseModel):
    """A versioned set of audio fixtures for the fixed finance cases."""

    version: str = Field(pattern=r"^[a-zA-Z0-9_.-]{1,48}$")
    cases: Literal["voice-v1"]
    synthetic_financial_data: Literal[True]
    fixtures: list[Fixture]


def _load(path: Path) -> Manifest:
    manifest = Manifest.model_validate_json(path.read_bytes())
    combinations = {(item.case, item.speaker, item.condition) for item in manifest.fixtures}
    if len(combinations) != len(manifest.fixtures):
        raise ValueError("Each case, speaker and condition must be unique.")
    if any(item.case not in _CASES or item.audio.suffix not in _MIME for item in manifest.fixtures):
        raise ValueError("Use the listed case IDs and WebM, Ogg or MP4 recordings.")
    paths = {(path.parent / item.audio).resolve() for item in manifest.fixtures}
    if len(paths) != len(manifest.fixtures):
        raise ValueError("Use a separate recording file for each fixture.")
    for case in _CASES:
        clean = {
            speaker
            for key, speaker, condition in combinations
            if key == case and condition == "clean"
        }
        noisy = {
            speaker
            for key, speaker, condition in combinations
            if key == case and condition == "moderate"
        }
        if len(clean & noisy) < 3:
            raise ValueError(
                f"{case} needs clean and moderate recordings from at least three speakers."
            )
    return manifest


async def evaluate(
    manifest: Manifest, directory: Path, settings: Settings, *, auto_detect: bool = False
) -> dict:
    """Run STT, then the same understanding and reconciliation used for typed chat."""
    assert settings.gcp_project
    speech = GoogleSpeechTranscriber(
        project=settings.gcp_project,
        location=settings.voice_location,
        model=settings.voice_model,
        timeout_seconds=settings.voice_timeout_seconds,
    )
    llm = build_llm_client(settings)
    latencies = []
    scores = []
    for item in manifest.fixtures:
        language, _, fields = _CASES[item.case]
        score: dict = {"case": item.case, "speaker": item.speaker, "condition": item.condition}
        stage = "decode"
        try:
            with (directory / item.audio).open("rb") as clip:
                audio = await decode_audio(clip.read(MAX_AUDIO_BYTES + 1), _MIME[item.audio.suffix])
            stage = "transcription"
            started = time.perf_counter()
            try:
                spoken = await speech.transcribe(
                    audio, "auto" if auto_detect else SPEECH_LANGUAGES[language]
                )
            finally:
                latency = round((time.perf_counter() - started) * 1000, 1)
                latencies.append(latency)
                score["speechMs"] = latency
            score["languageMatched"] = spoken.language == SPEECH_LANGUAGES[language]
            stage = "understanding"
            reply_language = detect_reply_language(spoken.transcript) or "english"
            result = await llm.understand(
                replace(_request(spoken.transcript), assistant_language=reply_language)
            )
            final = result.understanding
            if result.source != "rules":
                final = reconcile(
                    final,
                    spoken.transcript,
                    today=TODAY,
                    locale="en-IN",
                    account_names=ACCOUNTS,
                    friend_names=FRIENDS,
                )
            score["rulesFallback"] = result.degraded
            expected = {"intent": "record_transactions", "transactions": [fields]}
            score["outcome"] = "finance_fields" if check(expected, final) else "exact"
        except Exception as error:
            # Provider exceptions and mismatched values may contain the transcript.
            score["outcome"] = stage
            score["error"] = error.code if isinstance(error, DomainError) else type(error).__name__
        scores.append(score)
    return {
        "version": manifest.version,
        "cases": _CASE_VERSION,
        "provider": "google-cloud-speech-v2",
        "model": settings.voice_model,
        "region": settings.voice_location,
        "autoDetect": auto_detect,
        "speechP50Ms": statistics.median(latencies) if latencies else None,
        "speechP95Ms": statistics.quantiles(latencies, n=20, method="inclusive")[18]
        if len(latencies) > 1
        else None,
        "exact": sum(item["outcome"] == "exact" for item in scores),
        "languageMatched": sum(item.get("languageMatched") is True for item in scores),
        "total": len(scores),
        "fixtures": scores,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--env-file", default=".env")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--scripts", action="store_true")
    parser.add_argument("--auto-detect", action="store_true")
    args = parser.parse_args()
    if args.scripts:
        for case, (language, script, _) in _CASES.items():
            print(f"{case} ({language})  {script}")
        return
    if not args.manifest or not args.output:
        parser.error("Supply --manifest and --output for the opt-in live evaluation.")
    try:
        manifest = _load(args.manifest)
        settings = Settings(_env_file=args.env_file, voice_enabled=True, llm_provider="gemini")
    except (OSError, ValidationError):
        parser.error("The manifest or Google Speech/Vertex configuration is invalid.")
    except ValueError as error:
        parser.error(str(error))
    report = asyncio.run(
        evaluate(manifest, args.manifest.parent, settings, auto_detect=args.auto_detect)
    )
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    if args.auto_detect and report["languageMatched"] != report["total"]:
        raise SystemExit(
            f"Detected language matched {report['languageMatched']}/{report['total']} fixtures."
        )
    if report["exact"] != report["total"]:
        raise SystemExit(f"Exact fields matched {report['exact']}/{report['total']} fixtures.")
    print(f"Exact fields matched {report['exact']}/{report['total']} fixtures.")


if __name__ == "__main__":
    main()
