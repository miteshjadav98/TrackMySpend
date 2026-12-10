"""Manage loan reminders using transfers already recorded in the ledger."""

from calendar import monthrange
from datetime import date, timedelta
from typing import Any, Literal, cast
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from finance_core.accounts.debt_models import DebtPlan
from finance_core.accounts.debt_schemas import (
    DebtCadence,
    DebtDueAction,
    DebtPlanInput,
    DebtPlanView,
    LoanPlanOverview,
    LoanRepayment,
)
from finance_core.accounts.models import LIABILITY_KINDS, Account
from finance_core.accounts.service import require_current_account_name
from finance_core.audit.service import operation_recorded, record_audit
from finance_core.clock import Clock
from finance_core.errors import ConflictError, NotFoundError, ValidationFailedError
from finance_core.money import MoneyError, to_minor
from finance_core.schemas import MoneyAmount
from finance_core.transactions.models import Transaction
from finance_core.users.context import UserContext


def _shift_due(day: date, cadence: str, due_day: int, direction: int) -> date:
    if cadence in ("weekly", "fortnightly"):
        return day + timedelta(days=(7 if cadence == "weekly" else 14) * direction)
    months = {"monthly": 1, "quarterly": 3, "yearly": 12}[cadence]
    year, month_index = divmod(day.year * 12 + day.month - 1 + direction * months, 12)
    month = month_index + 1
    return date(year, month, min(due_day, monthrange(year, month)[1]))


def _snapshot(plan: DebtPlan) -> dict[str, Any]:
    return {
        "lender": plan.lender,
        "installmentMinor": plan.installment_minor,
        "cadence": plan.cadence,
        "nextDueDate": plan.next_due_date.isoformat(),
        "dueDay": plan.due_day,
        "note": plan.note,
    }


def _matches_plan(plan: DebtPlan | None, expected: DebtPlanInput | None, currency: str) -> bool:
    if plan is None or expected is None:
        return plan is None and expected is None
    return (
        plan.lender == expected.lender
        and plan.cadence == expected.cadence
        and plan.next_due_date == expected.next_due_date
        and plan.note == expected.note
        and plan.installment_minor
        == (to_minor(expected.installment, currency) if expected.installment is not None else None)
    )


class DebtPlanService:
    """Read and change a user's loan reminder under the owning account lock."""

    def __init__(self, session: AsyncSession, clock: Clock) -> None:
        self._session = session
        self._clock = clock

    async def _loan(self, ctx: UserContext, account_id: UUID, *, lock: bool = False) -> Account:
        query = select(Account).where(Account.id == account_id, Account.user_id == ctx.user_id)
        if lock:
            query = query.with_for_update().execution_options(populate_existing=True)
        account = await self._session.scalar(query)
        if account is None:
            raise NotFoundError("Account not found.")
        if account.kind != "loan":
            raise ValidationFailedError("Choose a loan account.")
        return account

    async def overview(self, ctx: UserContext, account_id: UUID) -> LoanPlanOverview:
        account = await self._loan(ctx, account_id)
        plan = await self._session.get(DebtPlan, account_id)
        return await self._overview(ctx, account, plan)

    async def unpaid_plans(self, ctx: UserContext, account_ids: set[UUID]) -> list[DebtPlanView]:
        if not account_ids:
            return []
        rows = await self._session.execute(
            select(Account, DebtPlan)
            .join(DebtPlan, DebtPlan.account_id == Account.id)
            .where(
                Account.user_id == ctx.user_id,
                Account.id.in_(account_ids),
                Account.kind == "loan",
                Account.is_archived.is_(False),
            )
            .order_by(DebtPlan.next_due_date, Account.id)
        )
        plans = []
        for account, plan in rows:
            overview = await self._overview(ctx, account, plan)
            if overview.plan is not None and overview.plan.due_state != "paid":
                plans.append(overview.plan)
        return plans

    async def _overview(
        self, ctx: UserContext, account: Account, plan: DebtPlan | None
    ) -> LoanPlanOverview:
        today = ctx.today(self._clock)
        repayments = (
            select(Transaction.id, Transaction.occurred_on, Transaction.amount_minor)
            .join(Account, Account.id == Transaction.account_id)
            .where(
                Transaction.user_id == ctx.user_id,
                Transaction.type == "transfer",
                Transaction.to_account_id == account.id,
                Transaction.currency == account.currency,
                Transaction.deleted_at.is_(None),
                Transaction.occurred_on <= today,
                Account.user_id == ctx.user_id,
                Account.kind.not_in(LIABILITY_KINDS),
            )
            .cte()
        )
        cycle_total = select(func.coalesce(func.sum(repayments.c.amount_minor), 0))
        if plan is not None:
            previous_due = _shift_due(plan.next_due_date, plan.cadence, plan.due_day, -1)
            # Adjacent due cycles share a boundary date that belongs to the earlier cycle.
            cycle_total = cycle_total.where(
                repayments.c.occurred_on > previous_due,
                repayments.c.occurred_on <= plan.next_due_date,
            )
        recent = (
            select(repayments)
            .order_by(repayments.c.occurred_on.desc(), repayments.c.id.desc())
            .limit(5)
            .subquery()
        )
        # The total and recent entries are read from the same ledger snapshot.
        rows = (
            await self._session.execute(
                select(recent, cycle_total.scalar_subquery()).order_by(
                    recent.c.occurred_on.desc(), recent.c.id.desc()
                )
            )
        ).all()
        paid = int(rows[0][3]) if rows else 0
        recent_repayments = [
            LoanRepayment(
                transaction_id=row.id,
                occurred_on=row.occurred_on,
                amount=MoneyAmount.of(row.amount_minor, account.currency, ctx.locale),
            )
            for row in rows
        ]
        view = None
        if plan is not None:
            due_state: Literal["upcoming", "due", "overdue", "paid"] = "upcoming"
            installment = plan.installment_minor
            if installment is not None and paid >= installment:
                due_state = "paid"
            elif plan.next_due_date < today:
                due_state = "overdue"
            elif plan.next_due_date == today:
                due_state = "due"
            view = DebtPlanView(
                account_id=account.id,
                lender=plan.lender,
                cadence=cast(DebtCadence, plan.cadence),
                next_due_date=plan.next_due_date,
                note=plan.note,
                installment=(
                    MoneyAmount.of(installment, account.currency, ctx.locale)
                    if installment is not None
                    else None
                ),
                due_state=due_state,
                paid_this_cycle=MoneyAmount.of(paid, account.currency, ctx.locale),
            )
        return LoanPlanOverview(plan=view, recent_repayments=recent_repayments)

    async def replace(
        self,
        ctx: UserContext,
        account_id: UUID,
        data: DebtPlanInput,
        *,
        request_id: str | None,
        expected: DebtPlanInput | None = None,
        expected_account_name: str | None = None,
        operation_id: UUID | None = None,
    ) -> tuple[LoanPlanOverview, bool]:
        account = await self._loan(ctx, account_id, lock=True)
        plan = await self._session.get(DebtPlan, account_id, populate_existing=True)
        if operation_id is not None:
            if await operation_recorded(
                self._session,
                user_id=ctx.user_id,
                entity_type="debt_plan",
                entity_id=account_id,
                operation_id=operation_id,
            ):
                return await self._overview(ctx, account, plan), False
            if not _matches_plan(plan, expected, account.currency):
                raise ConflictError(
                    "The debt plan has changed. Review the current plan before saving.",
                    code="debt_plan_changed",
                )
        require_current_account_name(account, expected_account_name)
        try:
            installment = (
                to_minor(data.installment, account.currency)
                if data.installment is not None
                else None
            )
        except MoneyError as error:
            raise ValidationFailedError(str(error), details={"field": "installment"}) from error
        due_day = data.next_due_date.day
        if (
            plan is not None
            and plan.next_due_date == data.next_due_date
            and plan.cadence == data.cadence
        ):
            due_day = plan.due_day
        try:
            _shift_due(data.next_due_date, data.cadence, due_day, -1)
        except (OverflowError, ValueError) as error:
            raise ValidationFailedError("Choose a later due date.") from error
        before = _snapshot(plan) if plan is not None else None
        if plan is None:
            plan = DebtPlan(account_id=account_id)
            self._session.add(plan)
        plan.lender = data.lender
        plan.installment_minor = installment
        plan.cadence = data.cadence
        plan.next_due_date = data.next_due_date
        plan.due_day = due_day
        plan.note = data.note or None
        after = _snapshot(plan)
        changed = before != after
        if changed:
            self._audit(
                ctx,
                plan,
                "created" if before is None else "updated",
                before,
                after,
                request_id,
                operation_id=operation_id,
            )
        view = await self._overview(ctx, account, plan)
        if changed:
            await self._session.commit()
        return view, changed

    async def move_due(
        self, ctx: UserContext, account_id: UUID, data: DebtDueAction, *, request_id: str | None
    ) -> tuple[LoanPlanOverview, bool]:
        account = await self._loan(ctx, account_id, lock=True)
        plan = await self._session.get(DebtPlan, account_id)
        if plan is None:
            raise NotFoundError("Debt plan not found.")
        try:
            target = _shift_due(data.expected_next_due_date, plan.cadence, plan.due_day, 1)
        except (OverflowError, ValueError) as error:
            raise ValidationFailedError(
                "The next due date is outside the supported range."
            ) from error
        if plan.next_due_date == target:
            return await self._overview(ctx, account, plan), False
        if plan.next_due_date != data.expected_next_due_date:
            raise ConflictError(
                "The due date has changed. Refresh before editing.", code="debt_due_changed"
            )
        before = _snapshot(plan)
        plan.next_due_date = target
        self._audit(ctx, plan, "due_" + data.action, before, _snapshot(plan), request_id)
        view = await self._overview(ctx, account, plan)
        await self._session.commit()
        return view, True

    async def delete(self, ctx: UserContext, account_id: UUID, *, request_id: str | None) -> bool:
        await self._loan(ctx, account_id, lock=True)
        plan = await self._session.get(DebtPlan, account_id)
        if plan is None:
            return False
        self._audit(ctx, plan, "deleted", _snapshot(plan), None, request_id)
        await self._session.delete(plan)
        await self._session.commit()
        return True

    def _audit(
        self,
        ctx: UserContext,
        plan: DebtPlan,
        action: str,
        before: dict[str, Any] | None,
        after: dict[str, Any] | None,
        request_id: str | None,
        *,
        operation_id: UUID | None = None,
    ) -> None:
        data: dict[str, Any] = {"before": before, "after": after}
        if operation_id is not None:
            data["operationId"] = str(operation_id)
        record_audit(
            self._session,
            user_id=ctx.user_id,
            actor="user",
            action=f"debt_plan.{action}",
            entity_type="debt_plan",
            entity_id=plan.account_id,
            data=data,
            request_id=request_id,
        )
