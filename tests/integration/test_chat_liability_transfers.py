"""Confirmed liability transfers use the ordinary ledger and replay semantics."""

from __future__ import annotations

import asyncio
import uuid
from typing import Any

import httpx
import pytest
from starlette.types import Message

from finance_core.llm.base import LLMUnavailableError
from finance_core.workflows import nodes
from tests.conftest import new_conversation, register, say
from tests.integration.test_bill_payment_allocations import _allocated, _allocation, _bill, _path
from tests.integration.test_chat_transfers import _saved
from tests.integration.test_transfers import TX, _account


def _submit(pending: dict[str, Any], value: str | None = None) -> dict[str, Any]:
    request = {"interactionId": pending["id"], "action": "submit"}
    if value is not None:
        request["value"] = value
    return request


async def test_confirmed_card_payment_replays_and_allocates_oldest_issued_bill_first(
    client: httpx.AsyncClient,
) -> None:
    await register(client)
    source = await _account(client, "HDFC")
    card = await _account(client, "ICICI", kind="credit_card")
    oldest = await _bill(
        client,
        card,
        totalDue="100",
        periodStart="2026-08-01",
        periodEnd="2026-08-31",
        statementDate="2026-09-01",
        dueDate="2026-09-24",
    )
    newer = await _bill(client, card, totalDue="100")
    chat = await new_conversation(client)

    offered = await say(client, chat, "paid 150 credit card bill from HDFC")
    question = offered["pendingInteraction"]
    assert question["reason"] == "liability_transfer"
    assert question["drafts"][0]["amount"]["amountMinor"] == 15000
    assert not (await client.get(TX)).json()["items"]
    key = str(uuid.uuid4())
    answer = _submit(question)
    [saved] = _saved(await say(client, chat, answer=answer, client_message_id=key))
    assert (saved["type"], saved["account"]["id"], saved["toAccount"]["id"]) == (
        "transfer",
        source["id"],
        card["id"],
    )
    assert await _allocated(client, _path(saved)) == [
        _allocation(oldest, 10000),
        _allocation(newer, 5000),
    ]
    retry = await say(client, chat, answer=answer, client_message_id=key)
    assert retry["replayed"]
    assert _saved(retry)[0]["id"] == saved["id"]
    assert len((await client.get(TX)).json()["items"]) == 1
    assert (await client.get("/api/v1/reports/summary")).json()["transactionCount"] == 0


@pytest.mark.parametrize(
    ("language", "command", "expected_label"),
    [
        ("english", "Paid 18000 toward Home Loan from HDFC", "Confirm transfer"),
        ("hinglish", "HDFC se Home Loan mein 18 hazaar rupaye chukaya", "Transfer confirm karein"),
        ("gujarati", "HDFC થી Home Loan માં ૧૮ હજાર રૂપિયા ચૂકવ્યા", "ટ્રાન્સફરની પુષ્ટિ કરો"),
    ],
)
async def test_localized_repayments_have_identical_ledger_directions(
    client: httpx.AsyncClient,
    language: str,
    command: str,
    expected_label: str,
) -> None:
    await register(client)
    assert (
        await client.patch("/api/v1/me/profile", json={"assistantLanguage": language})
    ).is_success
    bank = await _account(client, "HDFC")
    loan = await _account(client, "Home Loan", kind="loan")
    chat = await new_conversation(client)

    question = (await say(client, chat, command))["pendingInteraction"]
    assert question["type"] == "confirmation", question
    assert question["confirmLabel"] == expected_label
    [transaction] = _saved(await say(client, chat, answer=_submit(question)))
    assert transaction["amountMinor"] == 1_800_000
    assert transaction["currency"] == "INR"
    assert (transaction["account"]["id"], transaction["toAccount"]["id"]) == (
        bank["id"],
        loan["id"],
    )


async def test_borrowing_resolves_the_asset_destination_and_survives_provider_failure(
    client: httpx.AsyncClient,
    llm: Any,
) -> None:
    class Unavailable:
        async def understand(self, request: Any) -> Any:
            raise LLMUnavailableError("synthetic provider failure")

    await register(client)
    bank = await _account(client, "HDFC", currency="USD")
    await _account(client, "Rupee checking", currency="INR")
    loan = await _account(client, "Business Loan", kind="loan", currency="USD")
    chat = await new_conversation(client)
    llm.delegate = Unavailable()

    question = (await say(client, chat, "Borrowed 1200 from Business Loan"))["pendingInteraction"]
    assert question["field"] == "to_account"
    assert {option["value"] for option in question["options"]} == {bank["id"]}
    confirmation = (await say(client, chat, answer=_submit(question, bank["id"])))[
        "pendingInteraction"
    ]
    assert confirmation["drafts"][0]["amount"]["currency"] == "USD"
    [transaction] = _saved(await say(client, chat, answer=_submit(confirmation)))
    assert (transaction["account"]["id"], transaction["toAccount"]["id"]) == (
        loan["id"],
        bank["id"],
    )
    assert transaction["amountMinor"] == 120000


async def test_a_review_cannot_be_accepted_after_the_account_is_renamed(
    client: httpx.AsyncClient,
) -> None:
    await register(client)
    await _account(client, "HDFC")
    card = await _account(client, "ICICI", kind="credit_card")
    chat = await new_conversation(client)
    draft = (await say(client, chat, "paid 150 credit card bill from HDFC"))["pendingInteraction"]
    changed = await client.patch(f"/api/v1/accounts/{card['id']}", json={"name": "Renamed ICICI"})
    assert changed.is_success, changed.text

    result = await say(client, chat, answer=_submit(draft))
    assert "changed since you reviewed" in result["assistantMessage"]["content"]
    assert not (await client.get(TX)).json()["items"]
    await say(client, chat, answer=_submit(draft), expect=422)


async def test_review_can_follow_the_last_allowed_clarification(
    client: httpx.AsyncClient, settings: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "agent_max_clarification_rounds", 1)
    await register(client)
    bank = await _account(client, "HDFC")
    await _account(client, "Business Loan", kind="loan")
    chat = await new_conversation(client)

    question = (await say(client, chat, "Borrowed 1200 from Business Loan"))["pendingInteraction"]
    assert question["field"] == "to_account"
    review = (await say(client, chat, answer=_submit(question, bank["id"])))["pendingInteraction"]
    assert review["reason"] == "liability_transfer"
    assert not (await client.get(TX)).json()["items"]
    assert len(_saved(await say(client, chat, answer=_submit(review)))) == 1


async def test_confirmed_transfer_survives_a_stream_disconnect(
    app: Any, client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    await register(client)
    await _account(client, "HDFC")
    await _account(client, "ICICI", kind="credit_card")
    chat = await new_conversation(client)
    review = (await say(client, chat, "paid 150 credit card bill from HDFC"))["pendingInteraction"]
    answer = _submit(review)

    original = nodes.liability_transfer_is_current
    finish = asyncio.Event()

    async def wait_to_save(*args: Any) -> bool:
        await finish.wait()
        return await original(*args)

    monkeypatch.setattr(nodes, "liability_transfer_is_current", wait_to_save)
    key = str(uuid.uuid4())
    request = client.build_request(
        "POST",
        f"/api/v1/conversations/{chat}/messages/stream",
        json={"clientMessageId": key, "input": {"type": "interaction_response", **answer}},
    )
    disconnected = asyncio.Event()
    first_message = True

    async def receive() -> Message:
        nonlocal first_message
        if first_message:
            first_message = False
            return {"type": "http.request", "body": request.content, "more_body": False}
        await disconnected.wait()
        return {"type": "http.disconnect"}

    async def send(message: Message) -> None:
        if message["type"] == "http.response.start":
            assert message["status"] == 200
        if message["type"] == "http.response.body" and b"event: turn.started" in message.get(
            "body", b""
        ):
            disconnected.set()

    try:
        async with asyncio.timeout(5):
            await app(
                {
                    "type": "http",
                    "asgi": {"version": "3.0"},
                    "http_version": "1.1",
                    "method": "POST",
                    "scheme": "http",
                    "path": request.url.path,
                    "raw_path": request.url.raw_path,
                    "query_string": b"",
                    "headers": [(name.lower(), value) for name, value in request.headers.raw],
                    "client": ("127.0.0.1", 12345),
                    "server": ("testserver", 80),
                },
                receive,
                send,
            )
        assert disconnected.is_set()
        assert not (await client.get(TX)).json()["items"]
    finally:
        finish.set()

    async with asyncio.timeout(5):
        await asyncio.gather(*app.state.container.background)
    replay = await say(client, chat, answer=answer, client_message_id=key)
    assert replay["replayed"]
    assert len((await client.get(TX)).json()["items"]) == 1
