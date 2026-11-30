"""Credit-card bill editing, deletion, restoration, and replay through the API."""

import asyncio
from collections.abc import Callable
from typing import Any

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from finance_core.accounts import bills
from finance_core.audit.models import AuditEvent
from tests.conftest import register
from tests.integration.test_credit_card_bills import BILLS, STATEMENT
from tests.integration.test_transfers import ACCOUNTS, _account


async def test_bill_retries_preserve_the_original_create_key_and_audit_once(
    app: Any, client: httpx.AsyncClient
) -> None:
    await register(client)
    card = await _account(client, "Card", kind="credit_card")
    original = {**STATEMENT, "accountId": card["id"]}
    headers = {"Idempotency-Key": "card-2026-09-lifecycle"}
    created = await client.post(BILLS, json=original, headers=headers)
    assert created.status_code == 201, created.text
    bill_id = created.json()["id"]
    path = f"{BILLS}/{bill_id}"

    edit = {**STATEMENT, "totalDue": "140"}
    changed = await client.put(path, json=edit)
    assert changed.status_code == 200, changed.text
    assert changed.json()["totalDue"]["amountMinor"] == 14000
    assert (await client.put(path, json=edit)).json() == changed.json()
    replay = await client.post(BILLS, json=original, headers=headers)
    assert replay.status_code == 200, replay.text
    assert replay.json() == changed.json()
    reused = await client.post(BILLS, json={**edit, "accountId": card["id"]}, headers=headers)
    assert reused.status_code == 409, reused.text
    assert reused.json()["error"]["code"] == "idempotency_key_reused"

    assert (await client.delete(path)).status_code == 204
    assert (await client.delete(path)).status_code == 204
    assert (await client.get(BILLS)).json() == []
    assert (await client.put(path, json=edit)).status_code == 404
    deleted_replay = await client.post(BILLS, json=original, headers=headers)
    assert deleted_replay.status_code == 409, deleted_replay.text
    assert deleted_replay.json()["error"]["code"] == "credit_card_bill_deleted"

    restored = await client.post(f"{path}/restore")
    assert restored.status_code == 200, restored.text
    assert restored.json() == changed.json()
    assert (await client.post(f"{path}/restore")).json() == restored.json()

    async with app.state.container.session_factory() as session:
        events = (
            await session.execute(
                select(AuditEvent.action, AuditEvent.data)
                .where(AuditEvent.entity_id == bill_id)
                .order_by(AuditEvent.created_at, AuditEvent.id)
            )
        ).all()
    assert [action for action, _ in events] == [
        "credit_card_bill.created",
        "credit_card_bill.updated",
        "credit_card_bill.deleted",
        "credit_card_bill.restored",
    ]
    assert events[1].data["before"]["total_minor"] == 12050
    assert events[1].data["after"]["total_minor"] == 14000


async def test_bill_lifecycle_writes_are_scoped_to_the_owner(
    make_client: Callable[[], httpx.AsyncClient],
) -> None:
    owner, other = make_client(), make_client()
    await register(owner)
    await register(other)
    card = await _account(owner, "Card", kind="credit_card")
    created = await owner.post(BILLS, json={**STATEMENT, "accountId": card["id"]})
    assert created.status_code == 201, created.text
    path = f"{BILLS}/{created.json()['id']}"
    assert (await other.put(path, json=STATEMENT)).status_code == 404
    assert (await other.delete(path)).status_code == 404
    assert (await owner.delete(path)).status_code == 204
    assert (await other.post(f"{path}/restore")).status_code == 404


async def test_restore_and_record_cannot_both_claim_the_same_statement(
    client: httpx.AsyncClient,
) -> None:
    await register(client)
    card = await _account(client, "Card", kind="credit_card")
    body = {**STATEMENT, "accountId": card["id"]}
    created = await client.post(BILLS, json=body)
    assert created.status_code == 201, created.text
    path = f"{BILLS}/{created.json()['id']}"
    assert (await client.delete(path)).status_code == 204
    assert (
        await client.patch(f"{ACCOUNTS}/{card['id']}", json={"kind": "loan"})
    ).status_code == 200
    rejected = await client.post(f"{path}/restore")
    assert rejected.status_code == 409, rejected.text
    assert (
        await client.patch(f"{ACCOUNTS}/{card['id']}", json={"kind": "credit_card"})
    ).status_code == 200

    restored, replacement = await asyncio.gather(
        client.post(f"{path}/restore"), client.post(BILLS, json=body)
    )
    assert (restored.status_code, replacement.status_code) in [(200, 409), (409, 201)]
    assert len((await client.get(BILLS)).json()) == 1


async def test_a_database_audit_failure_rolls_back_the_bill_edit(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    await register(client)
    card = await _account(client, "Card", kind="credit_card")
    created = await client.post(BILLS, json={**STATEMENT, "accountId": card["id"]})
    assert created.status_code == 201, created.text
    original = created.json()
    record_audit = bills.record_audit

    def invalid_audit(*args: Any, **kwargs: Any) -> None:
        kwargs["actor"] = "invalid"
        record_audit(*args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(bills, "record_audit", invalid_audit)
        with pytest.raises(IntegrityError):
            await client.put(f"{BILLS}/{original['id']}", json={**STATEMENT, "totalDue": "125"})
    assert (await client.get(BILLS)).json() == [original]
