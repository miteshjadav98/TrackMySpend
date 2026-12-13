"""Conservative reply-language evidence for short chat commands."""

import pytest

from finance_core.agents.reply_language import detect_reply_language, stored_reply_language


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("મને ₹350 મળ્યા today", "gujarati"),
        ("मैंने ₹350 खर्च किए today", "hinglish"),
        ("Aaj ₹350 kharch kiya", "hinglish"),
        ("Mera HDFC balance kitna hai?", "hinglish"),
        ("Aaje ₹350 kharch karyo", "gujarati"),
        ("Mara HDFC khata nu balance batavo", "gujarati"),
        ("Hello, kem cho?", "gujarati"),
        ("I spent 2 lakh on a laptop", "english"),
        ("Show my HDFC balance", "english"),
        ("Show balances", "english"),
        ("Spent ₹350", "english"),
        ("Hi", "english"),
        ("Thanks", "english"),
        ("₹૩૫૦", None),
        ("१२,५००.५०", None),
        ("USD 3,500", None),
        ("5 Dec", None),
        ("today", None),
        ("HDFC Savings", None),
        ("Business Account", None),
        ("Transfer Account", None),
        ("Savings Account Balance", None),
        ("Mare balance", None),
        ("Aaje dinner transfer", None),
        ("Please", None),
        ("Mira Patel", None),
        ("UPI", None),
        ("yes", None),
    ],
)
def test_language_switches_on_clear_evidence_only(text: str, expected: str | None) -> None:
    assert detect_reply_language(text) == expected


def test_stored_reply_language_is_validated() -> None:
    assert stored_reply_language({"assistantLanguage": "gujarati"}) == "gujarati"
    assert stored_reply_language({"assistantLanguage": "gu-IN"}) is None
    assert stored_reply_language({"assistantLanguage": ["gujarati"]}) is None
    assert stored_reply_language(None) is None
