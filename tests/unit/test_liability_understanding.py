"""Liability parsing, compatibility, and grounding across provider and rules paths."""

from dataclasses import replace

import pytest

from finance_core.llm.liabilities import read_liability, reconcile_liability, resolve_liability_date
from finance_core.llm.rules import RulesLLMClient
from finance_core.llm.schemas import LiabilitySpec, TurnUnderstanding
from tests.evals.liability_cases import LIABILITY_ACCOUNTS, LIABILITY_CASES
from tests.evals.understanding_cases import check
from tests.unit.test_understanding_eval import FRIENDS, TODAY, _request


@pytest.mark.parametrize("case", LIABILITY_CASES, ids=[case["text"] for case in LIABILITY_CASES])
async def test_three_language_liability_requests_ground_every_stated_field(case: dict) -> None:
    text = case["text"]
    request = replace(
        _request(text), assistant_language=case["language"], accounts=LIABILITY_ACCOUNTS
    )
    understanding = (await RulesLLMClient().understand(request)).understanding
    assert check(case, understanding) == []
    # Even a model that confidently invents a different amount uses the same grounded path.
    provider = TurnUnderstanding(
        intent="liability_transfer", liability=LiabilitySpec(amount="999999", currency="JPY")
    )
    reconciled = reconcile_liability(
        provider,
        text,
        today=TODAY,
        locale="en-IN",
        account_names=LIABILITY_ACCOUNTS,
        friend_names=FRIENDS,
    )
    assert reconciled == understanding


@pytest.mark.parametrize(
    ("text", "intent"),
    [
        ("Transferred 15000 from HDFC to ICICI", "record_transactions"),
        ("Paid electricity bill 1500 from HDFC", "record_transactions"),
        ("Paid ₹350 for dinner using ICICI credit card", "record_transactions"),
        ("Spent 300 on a book about net worth", "record_transactions"),
        ("Paid 300 for an account balance report from HDFC", "record_transactions"),
        ("Who owes me money?", "balance_question"),
        ("How much do I owe Jaymin?", "balance_question"),
        ("Paid Jaymin ₹500 for his loan", "record_transactions"),
        ("Show my recent bills", "search_transactions"),
        ("How much did I spend this month?", "spending_summary"),
        ("Show my spending trend for last month", "spending_report"),
        ("Do not pay 15000 credit card bill from HDFC", "help"),
    ],
)
async def test_ordinary_chat_commands_keep_the_existing_workflow(text: str, intent: str) -> None:
    understanding = (await RulesLLMClient().understand(_request(text))).understanding
    assert understanding.intent == intent


def test_paying_toward_a_loan_balance_stays_a_repayment() -> None:
    actual = read_liability(
        "Paid 100 toward Home Loan balance from HDFC",
        today=TODAY,
        locale="en-IN",
        account_names=LIABILITY_ACCOUNTS,
    )
    assert actual is not None and actual.liability is not None
    assert actual.intent == "liability_transfer"
    assert actual.liability.transfer_kind == "repayment"
    assert actual.liability.account == "Home Loan"
    assert actual.liability.asset_account == "HDFC"
    assert actual.liability.amount == "100"


@pytest.mark.parametrize(
    ("text", "named"),
    [
        ("Paid 15,000 FutureCard credit card bill from HDFC", "FutureCard"),
        ("Paid ₹100 from HDFC toward my Travel Rewards credit card bill", "Travel Rewards"),
        ("Paid ₹100 on my credit card bill from HDFC", None),
        ("Paid ₹500 for the credit card bill from HDFC", None),
    ],
)
def test_explicit_unmatched_card_name_is_retained_for_clarification(
    text: str, named: str | None
) -> None:
    actual = read_liability(text, today=TODAY, locale="en-IN", account_names=LIABILITY_ACCOUNTS)
    assert actual is not None and actual.liability is not None
    assert actual.intent == "liability_transfer"
    assert actual.liability.asset_account == "HDFC"
    assert actual.liability.account == named


def test_ambiguous_liability_amount_is_not_accepted_from_the_model() -> None:
    provider = TurnUnderstanding(
        intent="liability_transfer",
        liability=LiabilitySpec(amount="150", account="ICICI", asset_account="HDFC"),
    )
    actual = reconcile_liability(
        provider,
        "Pay 150 or 180 credit card bill from HDFC",
        today=TODAY,
        locale="en-IN",
        account_names=LIABILITY_ACCOUNTS,
    )
    assert actual.intent == "liability_transfer"
    assert actual.liability is not None
    assert actual.liability.amount is None
    assert actual.liability.account is None
    assert actual.liability.asset_account == "HDFC"


def test_money_and_calendar_inputs_keep_their_exact_meaning() -> None:
    parsed = read_liability(
        "ICICI credit card bill amount USD 18.50 minimum ₹50 due 5 Dec",
        today=TODAY,
        locale="en-IN",
        account_names=LIABILITY_ACCOUNTS,
    )
    assert parsed is not None and parsed.liability is not None
    assert parsed.liability.amount == "18.5"
    assert parsed.liability.currency == "USD"
    assert parsed.liability.minimum_due == "50"
    assert parsed.liability.minimum_currency == "INR"
    assert parsed.liability.due_date == "2026-12-05"


@pytest.mark.parametrize(
    ("spoken", "due", "expected"),
    [
        ("5 Dec", True, "2026-12-05"),
        ("5 Dec", False, "2025-12-05"),
        ("5 Dec 2025", True, "2025-12-05"),
        ("૫ ડિસેમ્બર", True, "2026-12-05"),
        ("next Monday", True, "2026-10-26"),
        ("कल", True, None),
        ("કાલે", False, None),
    ],
)
def test_liability_date_resolution_uses_the_user_calendar(
    spoken: str, due: bool, expected: str | None
) -> None:
    resolved = resolve_liability_date(spoken, TODAY, "en-IN", due=due)
    assert (resolved.isoformat() if resolved else None) == expected
