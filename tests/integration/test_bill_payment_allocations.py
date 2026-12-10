"""Verify transfer allocations and explicit corrections through the public API."""

import asyncio
from collections.abc import Callable
from typing import Any

import httpx
from sqlalchemy import select

from finance_core.audit.models import AuditEvent
from tests.conftest import register
from tests.integration.test_credit_card_bills import BILLS, STATEMENT
from tests.integration.test_transfers import TX, _account, _transfer


async def _bill(client: httpx.AsyncClient, card: dict[str, Any], **changes: str) -> dict[str, Any]:
    result = await client.post(BILLS, json={**STATEMENT, "accountId": card["id"], **changes})
    assert result.status_code == 201, result.text
    return result.json()


def _path(payment: dict[str, Any]) -> str:
    return f"{BILLS}/payments/{payment['id']}/allocations"


def _allocation(bill: dict[str, Any], amount: int) -> dict[str, Any]:
    return {"billId": bill["id"], "amountMinor": amount}


async def _allocated(client: httpx.AsyncClient, path: str) -> list[dict[str, Any]]:
    result = await client.get(path)
    assert result.status_code == 200, result.text
    return result.json()["allocations"]  # type: ignore[no-any-return]


async def test_pre_statement_repayment_and_excess_remain_unallocated(
    client: httpx.AsyncClient,
) -> None:
    await register(client)
    source = await _account(client, "Bank")
    card = await _account(client, "Card", kind="credit_card")
    bill = await _bill(client, card)
    historical = await client.post(
        TX,
        json={
            "type": "transfer",
            "amount": "80",
            "accountId": source["id"],
            "toAccountId": card["id"],
            "occurredOn": "2026-09-30",
        },
    )
    assert historical.status_code == 201, historical.text
    historical_path = _path(historical.json())
    assert await _allocated(client, historical_path) == []
    rejected = await client.put(historical_path, json={"allocations": [_allocation(bill, 100)]})
    assert rejected.status_code == 422, rejected.text

    excess = await _transfer(client, source, card, "200")
    assert await _allocated(client, _path(excess)) == [_allocation(bill, 12050)]
    # Existing payment allocations never pay a statement issued after the transfer.
    later = await _bill(
        client,
        card,
        periodStart="2026-10-01",
        periodEnd="2026-10-31",
        statementDate="2026-11-01",
        dueDate="2026-11-30",
    )
    assert await _allocated(client, _path(excess)) == [_allocation(bill, 12050)]
    assert later["paidAmount"]["amountMinor"] == 0


async def test_replacement_gets_priority_and_survives_a_payment_edit_delete_and_restore(
    client: httpx.AsyncClient,
) -> None:
    await register(client)
    bank = await _account(client, "Bank")
    card = await _account(client, "Card", kind="credit_card")
    bill = await _bill(client, card)
    automatic = await _transfer(client, bank, card, "100")
    corrected = await _transfer(client, bank, card, "40")
    path = _path(corrected)
    assert await _allocated(client, path) == [_allocation(bill, 2050)]

    chosen = [_allocation(bill, 3500)]
    replacement = await client.put(path, json={"allocations": chosen})
    assert replacement.status_code == 200, replacement.text
    assert replacement.json()["allocations"] == chosen
    assert await _allocated(client, _path(automatic)) == [_allocation(bill, 8550)]

    transfer_path = f"{TX}/{corrected['id']}"
    shrunk = await client.patch(
        transfer_path, json={"version": corrected["version"], "amount": "25"}
    )
    assert shrunk.status_code == 200, shrunk.text
    assert await _allocated(client, path) == [_allocation(bill, 2500)]
    assert await _allocated(client, _path(automatic)) == [_allocation(bill, 9550)]

    removed = await client.delete(transfer_path)
    assert removed.status_code == 204, removed.text
    assert (await client.get(path)).status_code == 404
    assert await _allocated(client, _path(automatic)) == [_allocation(bill, 10000)]
    restored = await client.post(f"{transfer_path}/restore")
    assert restored.status_code == 200, restored.text
    assert await _allocated(client, path) == [_allocation(bill, 2500)]

    for _ in range(2):
        reset = await client.delete(path)
        assert reset.status_code == 204, reset.text
    assert await _allocated(client, path) == [_allocation(bill, 2050)]


async def test_invalid_or_replayed_corrections_create_no_additional_audit_events(
    app: Any, make_client: Callable[[], httpx.AsyncClient]
) -> None:
    owner, other = make_client(), make_client()
    await register(owner)
    await register(other)
    bank = await _account(owner, "Bank")
    card = await _account(owner, "Card", kind="credit_card")
    other_card = await _account(owner, "Other card", kind="credit_card")
    bill = await _bill(owner, card)
    unrelated = await _bill(owner, other_card)
    payment = await _transfer(owner, bank, card, "50")
    path = _path(payment)
    chosen = [_allocation(bill, 1000)]
    for _ in range(2):
        saved = await owner.put(path, json={"allocations": chosen})
        assert saved.status_code == 200, saved.text
    assert (await other.get(path)).status_code == 404
    assert (await other.put(path, json={"allocations": chosen})).status_code == 404
    assert (await other.delete(path)).status_code == 404
    for invalid in [chosen + chosen, [_allocation(bill, 5001)], [_allocation(unrelated, 1000)]]:
        rejected = await owner.put(path, json={"allocations": invalid})
        assert rejected.status_code == 422, rejected.text
    assert await _allocated(owner, path) == chosen

    async with app.state.container.session_factory() as session:
        events = (
            await session.scalars(
                select(AuditEvent).where(
                    AuditEvent.entity_id == payment["id"],
                    AuditEvent.action == "credit_card_bill.payment_allocations_replaced",
                )
            )
        ).all()
    assert [event.data for event in events] == [{"before": None, "after": {bill["id"]: 1000}}]


async def test_competing_corrections_cannot_overpay_the_same_bill(
    client: httpx.AsyncClient,
) -> None:
    await register(client)
    bank = await _account(client, "Bank")
    card = await _account(client, "Card", kind="credit_card")
    bill = await _bill(client, card)
    first = await _transfer(client, bank, card, "100")
    second = await _transfer(client, bank, card, "100")
    wanted = {"allocations": [_allocation(bill, 10000)]}
    responses = await asyncio.gather(
        client.put(_path(first), json=wanted), client.put(_path(second), json=wanted)
    )
    assert sorted(result.status_code for result in responses) == [200, 409]
    one, two = await _allocated(client, _path(first)), await _allocated(client, _path(second))
    assert sorted(item["amountMinor"] for item in one + two) == [2050, 10000]
