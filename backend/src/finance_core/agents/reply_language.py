"""Choose a reply language from bounded, local evidence in a sent message."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import TypeGuard

from finance_core.users.context import AssistantLanguage

_WORDS = re.compile(r"[a-z]+")
_GUJARATI_PHRASES = re.compile(
    r"\b(?:kem cho|gai kale|shu chhe|kharch kary[oua]|rupiya chukavya)\b"
)
_HINGLISH_PHRASES = re.compile(r"\b(?:kharch kiya|kar diya|kar do|kitna hai|paise mile)\b")
_GUJARATI_WORDS = frozenset(
    {
        "aaju",
        "aaje",
        "batavo",
        "chhe",
        "chhu",
        "chukavyo",
        "chukavya",
        "karyu",
        "karyo",
        "ketla",
        "ketli",
        "ketlu",
        "kyare",
        "maathi",
        "mathi",
        "maru",
        "mare",
        "mara",
        "maari",
        "rupiya",
        "thayu",
    }
)
_HINGLISH_WORDS = frozenset(
    {
        "aaj",
        "batao",
        "chukaya",
        "dekhao",
        "dikhao",
        "hai",
        "hain",
        "hisaab",
        "hua",
        "hui",
        "kab",
        "kaise",
        "kahan",
        "karna",
        "kitna",
        "kitne",
        "kitni",
        "kiya",
        "kiye",
        "kya",
        "maine",
        "mera",
        "mere",
        "meri",
        "mila",
        "mile",
        "mujhe",
        "pichle",
        "rupaye",
        "samjhao",
    }
)
_GUJARATI_VERBS = frozenset({"batavo", "chukavya", "chukavyo"})
_HINGLISH_VERBS = frozenset({"batao", "dekhao", "dikhao", "chukaya", "samjhao"})
_ENGLISH_GREETINGS = frozenset({"hello", "hey", "hi", "thanks", "thank you"})
_ENGLISH_REQUEST_STARTS = frozenset(
    {
        "add",
        "borrowed",
        "bought",
        "compare",
        "earned",
        "find",
        "list",
        "paid",
        "received",
        "record",
        "show",
        "spent",
        "transferred",
        "update",
    }
)
_ENGLISH_WORDS = _ENGLISH_REQUEST_STARTS | frozenset(
    {
        "are",
        "can",
        "did",
        "do",
        "give",
        "hello",
        "help",
        "how",
        "i",
        "is",
        "my",
        "need",
        "owe",
        "please",
        "thanks",
        "transfer",
        "want",
        "was",
        "what",
        "when",
        "where",
        "which",
        "who",
        "you",
    }
)


def is_reply_language(value: object) -> TypeGuard[AssistantLanguage]:
    """Validate an effective language read from persisted message metadata."""
    return value in ("english", "hinglish", "gujarati")


def stored_reply_language(meta: Mapping[str, object] | None) -> AssistantLanguage | None:
    """Read the effective reply language of a saved turn, if recorded."""
    value = meta.get("assistantLanguage") if meta else None
    return value if is_reply_language(value) else None


def detect_reply_language(text: str) -> AssistantLanguage | None:
    """Prefer script evidence, then distinct words. Leave ambiguous fragments unclassified."""
    gujarati_letters = 0
    devanagari_letters = 0
    for char in text:
        if char.isalpha():
            gujarati_letters += "\u0a80" <= char <= "\u0aff"
            devanagari_letters += "\u0900" <= char <= "\u097f"
    if gujarati_letters or devanagari_letters:
        return "gujarati" if gujarati_letters >= devanagari_letters else "hinglish"

    tokens = _WORDS.findall(text.casefold())
    # A single name, amount, date, payment method, or category can answer a question in any language.
    if not tokens:
        return None
    words = set(tokens)
    normalized = " ".join(tokens)
    gujarati = len(words & _GUJARATI_WORDS) + 2 * bool(_GUJARATI_PHRASES.search(normalized))
    hinglish = len(words & _HINGLISH_WORDS) + 2 * bool(_HINGLISH_PHRASES.search(normalized))
    if gujarati > hinglish and (gujarati >= 2 or words & _GUJARATI_VERBS):
        return "gujarati"
    if hinglish > gujarati and (hinglish >= 2 or words & _HINGLISH_VERBS):
        return "hinglish"
    if gujarati == hinglish and gujarati >= 2:
        return None
    # Finance nouns also occur in account names and mixed-language requests.
    if normalized in _ENGLISH_GREETINGS or len(words & _ENGLISH_WORDS) >= 2:
        return "english"
    if (
        not (gujarati or hinglish)
        and tokens[0] in _ENGLISH_REQUEST_STARTS
        and (len(tokens) > 1 or any(char.isdecimal() for char in text))
    ):
        return "english"
    return None
