"""Credit-card obligations through the public bills and accounts APIs."""

import asyncio
from collections.abc import Callable

import httpx
import pytest

from tests.conftest import register
from tests.integration.test_transfers import ACCOUNTS, _account

BILLS = "/api/v1/credit-card-bills"
STATEMENT = {
    "periodStart": "2026-09-01",
    "periodEnd": "2026-09-30",
    "statementDate": "2026-10-01",
    "dueDate": "2026-10-30",
    "totalDue": "120.50",
    "minimumDue": "10",
}


async def test_recording_a_bill_is_idempotent_and_leaves_the_account_balance_intact(
    client: httpx.AsyncClient,
) -> None:
    await register(client)
    card = await _account(
        client,
        "Travel card",
        kind="credit_card",
        currency="USD",
        balanceAnchor={"asOf": "2026-10-01", "amountMinor": 35000},
    )
    bill = {**STATEMENT, "accountId": card["id"]}
    headers = {"Idempotency-Key": "travel-card-2026-09"}

    created = await client.post(BILLS, json=bill, headers=headers)
    assert created.status_code == 201, created.text
    replay = await client.post(BILLS, json=bill, headers=headers)
    assert replay.status_code == 200, replay.text
    assert replay.json() == created.json()

    listing = await client.get(BILLS)
    assert listing.status_code == 200, listing.text
    [saved] = listing.json()
    assert saved["id"] == created.json()["id"]
    assert saved["status"] == "open"
    assert saved["totalDue"]["amountMinor"] == 12050
    assert saved["totalDue"]["currency"] == "USD"
    assert saved["minimumDue"]["amountMinor"] == 1000
    [after] = (await client.get(ACCOUNTS)).json()
    assert after["balance"]["amountMinor"] == 35000


@pytest.mark.parametrize(
    "change",
    [
        {"dueDate": "2026-09-30"},
        {"totalDue": "120.501"},
        {"minimumDue": "121"},
    ],
)
async def test_invalid_bills_leave_no_saved_obligation(
    client: httpx.AsyncClient, change: dict[str, str]
) -> None:
    await register(client)
    card = await _account(client, "Card", kind="credit_card")
    rejected = await client.post(BILLS, json={**STATEMENT, "accountId": card["id"], **change})
    assert rejected.status_code == 422, rejected.text
    assert (await client.get(BILLS)).json() == []


async def test_overlapping_periods_cannot_both_be_recorded(client: httpx.AsyncClient) -> None:
    await register(client)
    card = await _account(client, "Card", kind="credit_card")
    first = {**STATEMENT, "accountId": card["id"]}
    second = {
        **first,
        "periodStart": "2026-09-30",
        "periodEnd": "2026-10-15",
        "statementDate": "2026-10-15",
    }
    responses = await asyncio.gather(
        client.post(BILLS, json=first), client.post(BILLS, json=second)
    )
    assert sorted(response.status_code for response in responses) == [201, 409]
    assert len((await client.get(BILLS)).json()) == 1


async def test_only_the_card_owner_can_record_and_read_their_bill(
    make_client: Callable[[], httpx.AsyncClient],
) -> None:
    owner, other = make_client(), make_client()
    await register(owner)
    await register(other)
    bank = await _account(owner, "Bank")
    card = await _account(owner, "Card", kind="credit_card")
    bill = {**STATEMENT, "accountId": card["id"], "dueDate": "2026-10-10"}
    assert (await owner.post(BILLS, json={**bill, "accountId": bank["id"]})).status_code == 422
    assert (await other.post(BILLS, json=bill)).status_code == 404
    created = await owner.post(BILLS, json=bill)
    assert created.status_code == 201, created.text
    assert created.json()["status"] == "overdue"
    assert (await other.get(BILLS)).json() == []


async def test_a_card_with_a_bill_cannot_become_a_loan(client: httpx.AsyncClient) -> None:
    await register(client)
    card = await _account(client, "Card", kind="credit_card")
    created = await client.post(BILLS, json={**STATEMENT, "accountId": card["id"]})
    assert created.status_code == 201, created.text
    changed = await client.patch(f"{ACCOUNTS}/{card['id']}", json={"kind": "loan"})
    assert changed.status_code == 409, changed.text
