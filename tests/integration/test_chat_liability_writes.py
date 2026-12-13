"""Confirmed bill and debt-plan writes through the normal chat turn endpoints."""

from __future__ import annotations

from typing import Any
from uuid import UUID, uuid4

import httpx
from sqlalchemy import func, select

from finance_api.main import create_app
from finance_core.accounts.debt_plans import DebtPlanService
from finance_core.accounts.debt_schemas import DebtPlanInput
from finance_core.audit.models import AuditEvent
from finance_core.llm.base import UnderstandRequest, UnderstandResult
from finance_core.llm.rules import RulesLLMClient
from finance_core.llm.schemas import LiabilitySpec, TurnUnderstanding
from finance_core.users.context import UserContext
from tests.conftest import new_conversation, register, say
from tests.integration.test_credit_card_bills import BILLS, STATEMENT
from tests.integration.test_transfers import TX, _account

PLANS = "/api/v1/debt-plans"


class _LiabilityScript(RulesLLMClient):
    """Keep these workflow cases independent of the extraction corpus."""

    def __init__(self, text: str, understanding: TurnUnderstanding) -> None:
        self._text = text
        self._understanding = understanding

    async def understand(self, request: UnderstandRequest) -> UnderstandResult:
        if request.text == self._text:
            return UnderstandResult(self._understanding, source="rules", latency_ms=0)
        return await super().understand(request)


def _submit(question: dict[str, Any], value: str | None = None) -> dict[str, Any]:
    return {"interactionId": question["id"], "action": "submit", "value": value}


def _receipt(result: dict[str, Any]) -> dict[str, Any]:
    [receipt] = [item for item in result["assistantMessage"]["ui"] if item["type"] == "liability"]
    return receipt


async def test_card_bill_uses_owned_accounts_and_fixed_currency_then_saves_only_on_confirm(
    client: httpx.AsyncClient, make_client: Any, llm: Any
) -> None:
    await register(client)
    outsider = make_client()
    await register(outsider)
    await _account(outsider, "Hidden card", kind="credit_card", currency="USD")
    card = await _account(client, "HDFC Rewards", kind="credit_card")
    other_card = await _account(client, "HDFC Travel", kind="credit_card", currency="USD")
    await _account(client, "HDFC Savings")
    assert (
        await client.patch("/api/v1/me/profile", json={"assistantLanguage": "gujarati"})
    ).status_code == 200
    conversation = await new_conversation(client)
    text = "મારું બિલ તૈયાર કરો"
    llm.delegate = _LiabilityScript(
        text,
        TurnUnderstanding(
            intent="record_card_bill",
            liability=LiabilitySpec(
                account="HDFC",
                currency="USD",
                amount="350",
                period_start="2026-09-01",
                period_end="2026-09-30",
                statement_date="2026-10-01",
            ),
        ),
    )
    choice = (await say(client, conversation, text))["pendingInteraction"]
    assert choice["field"] == "account"
    assert {option["value"] for option in choice["options"]} == {card["id"], other_card["id"]}
    amount = (await say(client, conversation, answer=_submit(choice, card["id"])))[
        "pendingInteraction"
    ]
    assert (amount["field"], amount["currency"]) == ("amount", "INR")
    due = (await say(client, conversation, "૩૫૦.૭૫"))["pendingInteraction"]
    assert (due["inputKind"], due["field"], due["maxDate"]) == ("date", "due_date", None)
    review = (await say(client, conversation, "5 Dec"))["pendingInteraction"]
    assert review["reason"] == "liability_write"
    assert "2026-12-05" in review["message"]
    assert review["confirmLabel"] == "સાચવો"
    assert (await client.get(BILLS)).json() == []
    current = (await say(client, conversation, "હા"))["pendingInteraction"]
    assert current["type"] == "confirmation"
    assert (await client.get(BILLS)).json() == []
    expired = await say(client, conversation, answer=_submit(review), expect=422)
    assert expired["error"]["code"] == "interaction_expired"

    key = str(uuid4())
    saved = await say(client, conversation, answer=_submit(current), client_message_id=key)
    receipt = _receipt(saved)
    assert (receipt["kind"], receipt["language"]) == ("bill_saved", "gujarati")
    replay = await say(client, conversation, answer=_submit(current), client_message_id=key)
    assert replay["replayed"]
    assert replay["assistantMessage"]["id"] == saved["assistantMessage"]["id"]
    [bill] = (await client.get(BILLS)).json()
    assert bill["accountId"] == card["id"]
    assert bill["totalDue"]["amountMinor"] == 35_075
    assert bill["totalDue"]["currency"] == "INR"
    assert bill["dueDate"] == "2026-12-05"
    assert (await client.get(TX)).json()["items"] == []
    assert (await outsider.get(BILLS)).json() == []


async def test_bill_update_rechecks_the_statement_reviewed_in_chat(
    client: httpx.AsyncClient, llm: Any
) -> None:
    await register(client)
    card = await _account(client, "Yearly Card", kind="credit_card")
    created = await client.post(BILLS, json={**STATEMENT, "accountId": card["id"]})
    assert created.status_code == 201, created.text
    bill = created.json()
    conversation = await new_conversation(client)
    text = "Revise the statement"
    llm.delegate = _LiabilityScript(
        text,
        TurnUnderstanding(
            intent="update_card_bill",
            liability=LiabilitySpec(
                account="Yearly Card",
                amount="200",
                target_statement_date="2026-10-01",
            ),
        ),
    )
    first = (await say(client, conversation, text))["pendingInteraction"]
    assert first["reason"] == "liability_write"
    assert "₹200.00" in first["message"]
    external = await client.put(f"{BILLS}/{bill['id']}", json={**STATEMENT, "totalDue": "220"})
    assert external.status_code == 200, external.text
    rejected = await say(client, conversation, answer=_submit(first))
    assert "has changed" in rejected["assistantMessage"]["content"]
    assert rejected["pendingInteraction"] is None
    assert (await client.get(BILLS)).json()[0]["totalDue"]["amountMinor"] == 22_000

    reviewed = (await say(client, conversation, text))["pendingInteraction"]
    result = await say(client, conversation, answer=_submit(reviewed))
    receipt = _receipt(result)
    assert receipt["kind"] == "bill_saved"
    [updated] = (await client.get(BILLS)).json()
    assert updated["id"] == bill["id"]
    assert updated["totalDue"]["amountMinor"] == 20_000
    assert updated["minimumDue"]["amountMinor"] == 1_000


async def test_loan_plan_clarification_survives_restart(
    client: httpx.AsyncClient, llm: Any, settings: Any, clock: Any
) -> None:
    await register(client)
    loan = await _account(client, "Home Loan", kind="loan")
    await client.patch("/api/v1/me/profile", json={"assistantLanguage": "hinglish"})
    conversation = await new_conversation(client)
    text = "Mujhe mera loan plan chahiye"
    llm.delegate = _LiabilityScript(
        text,
        TurnUnderstanding(
            intent="record_debt_plan",
            liability=LiabilitySpec(account="Home Loan", amount="7,550", cadence="monthly"),
        ),
    )
    question = (await say(client, conversation, text))["pendingInteraction"]
    assert question["field"] == "lender"
    assert "lender" in question["message"]
    second = create_app(settings, llm=llm, clock=clock)
    async with (
        second.router.lifespan_context(second),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=second),
            base_url="http://testserver",
            headers={"Origin": "http://localhost:3000"},
            cookies=client.cookies,
        ) as restarted,
    ):
        detail = (await restarted.get(f"/api/v1/conversations/{conversation}")).json()
        assert detail["pendingInteraction"]["id"] == question["id"]
        due = (await say(restarted, conversation, "SBI"))["pendingInteraction"]
        assert due["field"] == "due_date"
        review = (await say(restarted, conversation, answer=_submit(due, "2026-12-08")))[
            "pendingInteraction"
        ]
        assert "SBI" in review["message"]
        assert "₹7,550.00" in review["message"]
        assert (await restarted.get(f"{PLANS}/{loan['id']}")).json()["plan"] is None
        result = await say(restarted, conversation, answer=_submit(review))
        receipt = _receipt(result)
        assert (receipt["kind"], receipt["language"]) == ("plan_saved", "hinglish")
    plan = (await client.get(f"{PLANS}/{loan['id']}")).json()["plan"]
    assert plan["lender"] == "SBI"
    assert plan["installment"]["amountMinor"] == 755_000
    assert plan["nextDueDate"] == "2026-12-08"


async def test_replaying_a_committed_loan_change_preserves_a_later_edit(
    app: Any, client: httpx.AsyncClient, clock: Any
) -> None:
    me = await register(client)
    loan = await _account(client, "Study Loan", kind="loan")
    ctx = UserContext(UUID(me["user"]["id"]), "INR", "Asia/Kolkata", "en-IN")
    account_id = UUID(loan["id"])
    operation = uuid4()
    first = DebtPlanInput.model_validate(
        {"lender": "SBI", "cadence": "monthly", "next_due_date": "2026-12-05", "installment": "500"}
    )
    factory = app.state.container.session_factory
    async with factory() as session:
        _, changed = await DebtPlanService(session, clock).replace(
            ctx,
            account_id,
            first,
            request_id="chat-create",
            operation_id=operation,
            expected_account_name=loan["name"],
        )
        assert changed
    external = await client.put(
        f"{PLANS}/{loan['id']}", json={**first.model_dump(mode="json"), "lender": "Axis"}
    )
    assert external.status_code == 200, external.text
    async with factory() as session:
        replay, changed = await DebtPlanService(session, clock).replace(
            ctx,
            account_id,
            first,
            request_id="chat-retry",
            operation_id=operation,
            expected_account_name=loan["name"],
        )
        assert not changed
        assert replay.plan is not None and replay.plan.lender == "Axis"
        count = await session.scalar(
            select(func.count(AuditEvent.id)).where(
                AuditEvent.user_id == ctx.user_id,
                AuditEvent.entity_type == "debt_plan",
                AuditEvent.entity_id == account_id,
                AuditEvent.data["operationId"].as_string() == str(operation),
            )
        )
        assert count == 1
