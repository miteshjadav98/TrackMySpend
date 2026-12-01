"""Read exact account and obligation snapshots through the existing chat entry point."""

from collections.abc import Callable
from typing import Any

import httpx
import pytest

from tests.conftest import new_conversation, register, say
from tests.integration.test_credit_card_bills import BILLS, STATEMENT
from tests.integration.test_debt_plans import PLAN, PLANS
from tests.integration.test_transfers import ACCOUNTS, _account, _transfer


def _card(result: dict[str, Any]) -> dict[str, Any]:
    return next(item for item in result["assistantMessage"]["ui"] if item["type"] == "liability")


def _anchor(minor: int) -> dict[str, Any]:
    return {"balanceAnchor": {"asOf": "2026-10-24", "amountMinor": minor}}


async def test_ambiguous_account_options_remain_scoped_and_expire_when_review_changes(
    make_client: Callable[[], httpx.AsyncClient],
) -> None:
    client, other = make_client(), make_client()
    await register(client)
    await register(other)
    savings = await _account(client, "HDFC Savings", **_anchor(74215))
    checking = await _account(client, "HDFC Checking", **_anchor(2000))
    private = await _account(other, "HDFC Private", **_anchor(999))
    conversation = await new_conversation(client)

    result = await say(client, conversation, "What is the balance for HDFC?")
    pending = result["pendingInteraction"]
    assert {option["value"] for option in pending["options"]} == {savings["id"], checking["id"]}
    assert "HDFC Private" not in str(result)
    response = {"interactionId": pending["id"], "action": "submit", "value": private["id"]}
    foreign = await say(client, conversation, answer=response, expect=422)
    assert foreign["error"]["code"] == "invalid_interaction_response"

    archived = await client.patch(f"{ACCOUNTS}/{checking['id']}", json={"isArchived": True})
    assert archived.status_code == 200, archived.text
    stale = await say(client, conversation, answer={**response, "value": checking["id"]})
    fresh = stale["pendingInteraction"]
    assert fresh["id"] != pending["id"]
    assert [option["value"] for option in fresh["options"]] == [savings["id"]]
    expired = await say(
        client, conversation, answer={**response, "value": savings["id"]}, expect=422
    )
    assert expired["error"]["code"] == "interaction_expired"

    chosen = await say(
        client,
        conversation,
        answer={"interactionId": fresh["id"], "action": "submit", "value": savings["id"]},
    )
    card = _card(chosen)
    assert card["version"] == 1
    assert card["accountHref"] == f"/accounts?account={savings['id']}"
    [account] = card["accounts"]
    assert account["balance"]["amountMinor"] == 74215


async def test_position_keeps_every_currency_separate_and_never_invents_unknown_totals(
    client: httpx.AsyncClient,
) -> None:
    await register(client)
    await _account(client, "Savings", **_anchor(176501))
    await _account(client, "Card", kind="credit_card", **_anchor(35018))
    unknown = await _account(client, "New bank")
    await _account(client, "Travel cash", currency="USD", **_anchor(2300))
    unknown_cad = await _account(client, "Canadian bank", currency="CAD")
    conversation = await new_conversation(client)

    result = await say(client, conversation, "Show my net position")
    card = _card(result)
    assert card["kind"] == "account_position"
    positions = {item["currency"]: item for item in card["positions"]}
    assert set(positions) == {"INR", "USD", "CAD"}
    assert positions["INR"]["assets"]["amountMinor"] == 176501
    assert positions["INR"]["liabilities"]["amountMinor"] == 35018
    assert positions["INR"]["net"]["amountMinor"] == 141483
    assert positions["INR"]["excludedAccounts"][0]["id"] == unknown["id"]
    assert positions["USD"]["net"]["amountMinor"] == 2300
    assert positions["CAD"]["net"] is None
    assert positions["CAD"]["excludedAccounts"][0]["id"] == unknown_cad["id"]

    focused = _card(await say(client, conversation, "Show my CAD net position"))
    assert [item["currency"] for item in focused["positions"]] == ["CAD"]
    named = _card(await say(client, conversation, "Show my New bank balance"))
    [account] = named["accounts"]
    assert account["id"] == unknown["id"]
    assert account["balance"] is None
    assert account["balanceState"] == "missing_anchor"


@pytest.mark.parametrize(
    ("language", "phrase", "expected_text"),
    [
        ("english", "What is my next due payment?", "next payments"),
        ("hinglish", "Payment due kab hai?", "agle payments"),
        ("gujarati", "આગામી ચુકવણી ક્યારે છે?", "આગામી ચુકવણીઓ"),
    ],
)
async def test_due_queries_show_authoritative_unpaid_amounts_in_each_assistant_language(
    client: httpx.AsyncClient, language: str, phrase: str, expected_text: str
) -> None:
    await register(client)
    assert (
        await client.patch("/api/v1/me/profile", json={"assistantLanguage": language})
    ).status_code == 200
    bank = await _account(client, "Bank")
    card = await _account(client, "Travel card", kind="credit_card")
    loan = await _account(client, "Home loan", kind="loan")
    paid_card = await _account(client, "Paid card", kind="credit_card")
    for account in (card, paid_card):
        bill = await client.post(
            BILLS,
            json={
                **STATEMENT,
                "accountId": account["id"],
                "dueDate": "2026-10-15",
            },
        )
        assert bill.status_code == 201, bill.text
    plan = await client.put(f"{PLANS}/{loan['id']}", json=PLAN)
    assert plan.status_code == 200, plan.text
    await _transfer(client, bank, card, "35")
    await _transfer(client, bank, paid_card, "120.50")
    conversation = await new_conversation(client)

    result = await say(client, conversation, phrase)
    assert expected_text in result["assistantMessage"]["content"].casefold()
    saved = _card(result)
    assert saved["language"] == language
    assert saved["kind"] == "next_due"
    card_due, loan_due = saved["obligations"]
    assert [item["account"]["id"] for item in (card_due, loan_due)] == [card["id"], loan["id"]]
    assert (card_due["dueOn"], card_due["status"]) == ("2026-10-15", "overdue")
    assert card_due["amount"]["amountMinor"] == 8550
    assert card_due["paid"]["amountMinor"] == 3500
    assert (loan_due["dueOn"], loan_due["status"]) == ("2026-10-24", "due")
    assert loan_due["amount"]["amountMinor"] == 2025
