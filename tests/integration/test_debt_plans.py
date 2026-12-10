"""Exercise loan reminders and their ledger effects through the API."""

import asyncio
from collections.abc import Callable

import httpx

from tests.conftest import register
from tests.integration.test_transfers import ACCOUNTS, _account, _transfer

PLANS = "/api/v1/debt-plans"
PLAN = {
    "lender": "Cooperative bank",
    "installment": "20.25",
    "cadence": "monthly",
    "nextDueDate": "2026-10-24",
    "note": "Manual repayment",
}


async def test_loan_progress_uses_transfers_and_balance_can_be_reconciled(
    client: httpx.AsyncClient,
) -> None:
    await register(client)
    bank = await _account(client, "Bank", balanceAnchor={"asOf": "2026-10-01", "amountMinor": 0})
    loan = await _account(
        client, "Loan", kind="loan", balanceAnchor={"asOf": "2026-10-01", "amountMinor": 0}
    )
    url = f"{PLANS}/{loan['id']}"
    created = await client.put(url, json=PLAN)
    assert created.status_code == 200, created.text
    assert created.json()["plan"]["dueState"] == "due"
    assert (await client.put(url, json=PLAN)).json() == created.json()
    await _transfer(client, loan, bank, "100")
    repayment = await _transfer(client, bank, loan, "25")
    result = (await client.get(url)).json()
    assert result["plan"]["dueState"] == "paid"
    assert result["plan"]["paidThisCycle"]["amountMinor"] == 2500
    assert [row["transactionId"] for row in result["recentRepayments"]] == [repayment["id"]]
    balances = {row["id"]: row for row in (await client.get(ACCOUNTS)).json()}
    assert balances[loan["id"]]["balance"]["amountMinor"] == 7500
    assert balances[bank["id"]]["balance"]["amountMinor"] == 7500
    reconciled = await client.patch(
        f"{ACCOUNTS}/{loan['id']}",
        json={
            "expectedUpdatedAt": balances[loan["id"]]["updatedAt"],
            "balanceAnchor": {"asOf": "2026-10-24", "amountMinor": 100},
        },
    )
    assert reconciled.status_code == 200, reconciled.text
    assert reconciled.json()["balance"]["amountMinor"] == 7600
    assert (await client.get(url)).json() == result


async def test_concurrent_due_actions_advance_once_and_keep_the_original_month_day(
    client: httpx.AsyncClient,
) -> None:
    await register(client)
    loan = await _account(client, "Loan", kind="loan")
    url = f"{PLANS}/{loan['id']}"
    initial = await client.put(url, json={**PLAN, "nextDueDate": "2026-01-31"})
    assert initial.json()["plan"]["dueState"] == "overdue"
    body = {"action": "skip", "expectedNextDueDate": "2026-01-31"}
    results = await asyncio.gather(
        client.post(f"{url}/due", json=body), client.post(f"{url}/due", json=body)
    )
    for result in results:
        assert result.status_code == 200, result.text
        assert result.json()["plan"]["nextDueDate"] == "2026-02-28"
    advanced = await client.post(
        f"{url}/due", json={"action": "advance", "expectedNextDueDate": "2026-02-28"}
    )
    assert advanced.json()["plan"]["nextDueDate"] == "2026-03-31"
    stale = await client.post(f"{url}/due", json=body)
    assert stale.status_code == 409
    assert (await client.get("/api/v1/transactions")).json()["items"] == []


async def test_repayment_counts_only_in_its_monthly_due_cycle(client: httpx.AsyncClient) -> None:
    await register(client)
    bank = await _account(client, "Bank")
    loan = await _account(client, "Loan", kind="loan")
    url = f"{PLANS}/{loan['id']}"
    created = await client.put(url, json={**PLAN, "nextDueDate": "2026-07-31"})
    assert created.status_code == 200, created.text
    repayment = await _transfer(client, bank, loan, "25")
    assert repayment["occurredOn"] == "2026-10-24"

    state = (await client.get(url)).json()
    overdue_dates = ("2026-07-31", "2026-08-31", "2026-09-30")
    for due in overdue_dates:
        plan = state["plan"]
        assert plan["nextDueDate"] == due
        assert plan["dueState"] == "overdue"
        assert plan["paidThisCycle"]["amountMinor"] == 0
        assert [row["transactionId"] for row in state["recentRepayments"]] == [repayment["id"]]
        advanced = await client.post(
            f"{url}/due", json={"action": "advance", "expectedNextDueDate": due}
        )
        assert advanced.status_code == 200, advanced.text
        state = advanced.json()

    assert state["plan"]["nextDueDate"] == "2026-10-31"
    assert state["plan"]["dueState"] == "paid"
    assert state["plan"]["paidThisCycle"]["amountMinor"] == 2500
    assert [row["transactionId"] for row in state["recentRepayments"]] == [repayment["id"]]


async def test_only_owned_loan_accounts_can_have_a_plan(
    make_client: Callable[[], httpx.AsyncClient],
) -> None:
    owner, other = make_client(), make_client()
    await register(owner)
    await register(other)
    bank = await _account(owner, "Bank")
    loan = await _account(owner, "Loan", kind="loan", currency="JPY")
    url = f"{PLANS}/{loan['id']}"
    assert (await owner.put(f"{PLANS}/{bank['id']}", json=PLAN)).status_code == 422
    assert (await other.put(url, json=PLAN)).status_code == 404
    assert (await owner.put(url, json=PLAN)).status_code == 422
    created = await owner.put(url, json={**PLAN, "installment": "20"})
    assert created.status_code == 200, created.text
    assert created.json()["plan"]["installment"]["currency"] == "JPY"
    change_kind = await owner.patch(f"{ACCOUNTS}/{loan['id']}", json={"kind": "credit_card"})
    assert change_kind.status_code == 409
    updated = await owner.put(url, json={**PLAN, "installment": None, "lender": "New lender"})
    assert updated.json()["plan"]["lender"] == "New lender"
    assert (await other.delete(url)).status_code == 404
    assert (await owner.delete(url)).status_code == 204
    assert (await owner.delete(url)).status_code == 204
    assert (await owner.get(url)).json() == {"plan": None, "recentRepayments": []}
