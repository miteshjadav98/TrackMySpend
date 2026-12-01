"""Exact numeric forms supported by the shared amount parser."""

from datetime import date
from decimal import Decimal

import pytest

from finance_core.llm.base import UnderstandRequest
from finance_core.llm.rules import RulesLLMClient
from finance_core.llm.schemas import ExtractedTransaction, TurnUnderstanding
from finance_core.money import amount_is_grounded, find_amounts, parse_amount_with_currency
from finance_core.workflows.reconcile import reconcile


@pytest.mark.parametrize(
    ("phrase", "value", "currency"),
    [
        ("૨૫૦.૭૫ રૂપિયા", "250.75", "INR"),
        ("દોઢ હજાર", "1500", None),
        ("डेढ़ हज़ार रुपये", "1500", "INR"),
        ("dhai lakh", "250000", None),
        ("૨ કરોડ", "20000000", None),
        ("૩ sau", "300", None),
    ],
)
def test_supported_forms_preserve_decimal_values_and_source_spans(
    phrase: str, value: str, currency: str | None
) -> None:
    assert parse_amount_with_currency(phrase) == (Decimal(value), currency)
    text = f"paid {phrase} to જયમિન"
    [mention] = find_amounts(text)
    assert text[mention.start : mention.end].strip() == phrase
    assert amount_is_grounded(Decimal(value), text)
    assert not amount_is_grounded(Decimal(value) + 1, text)


@pytest.mark.parametrize("phrase", ["sava 2 lakh", "साढ़े २ करोड़", "પોણા ૨ લાખ"])
def test_unsupported_modifiers_do_not_ground_the_unmodified_amount(phrase: str) -> None:
    assert not find_amounts(f"paid {phrase}")


async def test_named_transfer_is_grounded_in_the_written_accounts() -> None:
    request = UnderstandRequest(
        text="HDFC થી Paytm માં ૭૫૦ રૂપિયા ટ્રાન્સફર કર્યા",
        today=date(2026, 10, 24),
        timezone="Asia/Kolkata",
        base_currency="INR",
        locale="en-IN",
        categories=[],
        accounts=["HDFC", "Paytm", "SBI"],
    )
    offline = (await RulesLLMClient().understand(request)).understanding
    scripted = TurnUnderstanding(
        intent="record_transactions",
        transactions=[ExtractedTransaction(type="transfer", amount="750", account="SBI")],
    )
    reconciled = reconcile(
        scripted,
        request.text,
        today=request.today,
        locale=request.locale,
        account_names=request.accounts,
    )
    for result in (offline, reconciled):
        [transfer] = result.transactions
        assert transfer.type == "transfer"
        assert (transfer.account, transfer.to_account) == ("HDFC", "Paytm")
        assert transfer.amount == "750"
