"""Manage credit-card statement obligations independently of ledger writes."""

import json
from datetime import date
from decimal import Decimal
from hashlib import sha256
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from finance_core.accounts.bill_payments import bill_payment_state
from finance_core.accounts.bill_schemas import (
    CreditCardBillCreate,
    CreditCardBillUpdate,
    CreditCardBillView,
)
from finance_core.accounts.models import Account, CreditCardBill
from finance_core.accounts.service import require_current_account_name
from finance_core.audit.service import operation_recorded, record_audit
from finance_core.clock import Clock
from finance_core.errors import ConflictError, NotFoundError, ValidationFailedError
from finance_core.ids import uuid7
from finance_core.money import MoneyError, to_minor
from finance_core.schemas import MoneyAmount
from finance_core.users.context import UserContext


def _amount(amount: Decimal, currency: str, field: str) -> int:
    try:
        return to_minor(amount, currency)
    except MoneyError as error:
        raise ValidationFailedError(str(error), details={"field": field}) from error


def _bill_fields(account: Account, data: CreditCardBillUpdate) -> dict[str, Any]:
    if not data.period_start <= data.period_end <= data.statement_date <= data.due_date:
        raise ValidationFailedError(
            "Statement period, statement date and due date must be in order."
        )
    total = _amount(data.total_due, account.currency, "totalDue")
    minimum = (
        _amount(data.minimum_due, account.currency, "minimumDue")
        if data.minimum_due is not None
        else None
    )
    if minimum is not None and minimum > total:
        raise ValidationFailedError(
            "Minimum due cannot exceed total due.", details={"field": "minimumDue"}
        )
    return {
        "account_id": account.id,
        "period_start": data.period_start,
        "period_end": data.period_end,
        "statement_date": data.statement_date,
        "due_date": data.due_date,
        "total_minor": total,
        "minimum_minor": minimum,
    }


def _serialize_fields(fields: dict[str, Any]) -> dict[str, Any]:
    return {
        name: str(value) if isinstance(value, (date, UUID)) else value
        for name, value in fields.items()
    }


def _request_hash(fields: dict[str, Any]) -> str:
    encoded = json.dumps(_serialize_fields(fields), sort_keys=True, separators=(",", ":"))
    return sha256(encoded.encode()).hexdigest()


def _view(
    bill: CreditCardBill, currency: str, locale: str, today: date, paid_minor: int
) -> CreditCardBillView:
    remaining = bill.total_minor - paid_minor
    status: Literal["open", "partially_paid", "paid", "overdue"] = "open"
    if remaining == 0:
        status = "paid"
    elif bill.due_date < today:
        status = "overdue"
    elif paid_minor:
        status = "partially_paid"
    return CreditCardBillView(
        id=bill.id,
        account_id=bill.account_id,
        period_start=bill.period_start,
        period_end=bill.period_end,
        statement_date=bill.statement_date,
        due_date=bill.due_date,
        total_due=MoneyAmount.of(bill.total_minor, currency, locale),
        minimum_due=(
            MoneyAmount.of(bill.minimum_minor, currency, locale)
            if bill.minimum_minor is not None
            else None
        ),
        paid_amount=MoneyAmount.of(paid_minor, currency, locale),
        remaining_due=MoneyAmount.of(remaining, currency, locale),
        minimum_remaining=(
            MoneyAmount.of(max(0, bill.minimum_minor - paid_minor), currency, locale)
            if bill.minimum_minor is not None
            else None
        ),
        status=status,
    )


class CreditCardBillService:
    """Serialize bill lifecycle writes on the owning card account."""

    def __init__(self, session: AsyncSession, clock: Clock) -> None:
        self._session = session
        self._clock = clock

    async def list_bills(self, ctx: UserContext) -> list[CreditCardBillView]:
        today = ctx.today(self._clock)
        rows = await bill_payment_state(self._session, ctx.user_id, today)
        return [_view(bill, currency, ctx.locale, today, paid) for bill, currency, paid in rows]

    async def _current_view(self, ctx: UserContext, bill_id: UUID) -> CreditCardBillView:
        for bill in await self.list_bills(ctx):
            if bill.id == bill_id:
                return bill
        raise NotFoundError("Credit-card bill not found.")

    async def create(
        self,
        ctx: UserContext,
        data: CreditCardBillCreate,
        *,
        idempotency_key: str | None,
        request_id: str | None,
        expected_account_name: str | None = None,
    ) -> tuple[CreditCardBillView, bool]:
        # The account lock also serializes competing bill periods and account-kind changes.
        account = await self._session.scalar(
            select(Account)
            .where(Account.id == data.account_id, Account.user_id == ctx.user_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if account is None:
            raise NotFoundError("Account not found.")
        fields = _bill_fields(account, data)
        request_hash = _request_hash(fields) if idempotency_key is not None else None
        if idempotency_key is not None:
            replay = await self._replay(ctx, idempotency_key, fields)
            if replay is not None:
                return await self._current_view(ctx, replay.id), False

        require_current_account_name(account, expected_account_name)
        if account.kind != "credit_card":
            raise ValidationFailedError(
                "Choose a credit-card account.", details={"field": "accountId"}
            )
        await self._check_overlap(account, data)

        bill = await self._session.scalar(
            insert(CreditCardBill)
            .values(
                **fields,
                id=uuid7(),
                user_id=ctx.user_id,
                idempotency_key=idempotency_key,
                create_request_hash=request_hash,
            )
            .on_conflict_do_nothing(index_elements=["user_id", "idempotency_key"])
            .returning(CreditCardBill)
        )
        if bill is None:
            assert idempotency_key is not None
            replay = await self._replay(ctx, idempotency_key, fields)
            assert replay is not None
            return await self._current_view(ctx, replay.id), False

        record_audit(
            self._session,
            user_id=ctx.user_id,
            actor="user",
            action="credit_card_bill.created",
            entity_type="credit_card_bill",
            entity_id=bill.id,
            data={"accountId": str(account.id), "statementDate": data.statement_date.isoformat()},
            request_id=request_id,
        )
        view = await self._current_view(ctx, bill.id)
        await self._session.commit()
        return view, True

    async def update(
        self,
        ctx: UserContext,
        bill_id: UUID,
        data: CreditCardBillUpdate,
        *,
        request_id: str | None,
        expected: CreditCardBillUpdate | None = None,
        expected_account_name: str | None = None,
        operation_id: UUID | None = None,
    ) -> tuple[CreditCardBillView, bool]:
        """Replace the bill's statement details and keep it on the original card."""
        bill, account = await self._locked_bill(ctx, bill_id)
        if bill.deleted_at is not None:
            raise NotFoundError("Credit-card bill not found.")
        if operation_id is not None and await operation_recorded(
            self._session,
            user_id=ctx.user_id,
            entity_type="credit_card_bill",
            entity_id=bill.id,
            operation_id=operation_id,
        ):
            return await self._current_view(ctx, bill.id), False
        require_current_account_name(account, expected_account_name)
        fields = _bill_fields(account, data)
        before = {name: getattr(bill, name) for name in fields}
        if expected is not None and before != _bill_fields(account, expected):
            raise ConflictError(
                "The bill has changed. Review the current bill before saving.",
                code="credit_card_bill_changed",
            )
        if before == fields:
            return await self._current_view(ctx, bill.id), False
        await self._check_overlap(account, data, exclude_id=bill.id)

        # Bills created before the lifecycle migration have no fingerprint until their first edit.
        if bill.idempotency_key is not None and bill.create_request_hash is None:
            bill.create_request_hash = _request_hash(before)
        for name, value in fields.items():
            setattr(bill, name, value)
        audit_data: dict[str, Any] = {
            "before": _serialize_fields(before),
            "after": _serialize_fields(fields),
        }
        if operation_id is not None:
            audit_data["operationId"] = str(operation_id)
        record_audit(
            self._session,
            user_id=ctx.user_id,
            actor="user",
            action="credit_card_bill.updated",
            entity_type="credit_card_bill",
            entity_id=bill.id,
            data=audit_data,
            request_id=request_id,
        )
        await self._session.flush()
        view = await self._current_view(ctx, bill.id)
        await self._session.commit()
        return view, True

    async def delete(self, ctx: UserContext, bill_id: UUID, *, request_id: str | None) -> bool:
        """Remove a statement obligation while preserving its creation key."""
        bill, _ = await self._locked_bill(ctx, bill_id)
        if bill.deleted_at is not None:
            return False
        bill.deleted_at = self._clock.now()
        record_audit(
            self._session,
            user_id=ctx.user_id,
            actor="user",
            action="credit_card_bill.deleted",
            entity_type="credit_card_bill",
            entity_id=bill.id,
            data={
                "accountId": str(bill.account_id),
                "statementDate": bill.statement_date.isoformat(),
            },
            request_id=request_id,
        )
        await self._session.commit()
        return True

    async def restore(
        self, ctx: UserContext, bill_id: UUID, *, request_id: str | None
    ) -> tuple[CreditCardBillView, bool]:
        """Restore a deleted obligation after checking the card and active statements."""
        bill, account = await self._locked_bill(ctx, bill_id)
        if bill.deleted_at is None:
            return await self._current_view(ctx, bill.id), False
        if account.kind != "credit_card":
            raise ConflictError(
                "The account must be a credit card to restore this bill.",
                code="credit_card_bill_account_kind",
            )
        await self._check_overlap(account, bill)
        bill.deleted_at = None
        record_audit(
            self._session,
            user_id=ctx.user_id,
            actor="user",
            action="credit_card_bill.restored",
            entity_type="credit_card_bill",
            entity_id=bill.id,
            data={"accountId": str(account.id), "statementDate": bill.statement_date.isoformat()},
            request_id=request_id,
        )
        await self._session.flush()
        view = await self._current_view(ctx, bill.id)
        await self._session.commit()
        return view, True

    async def _locked_bill(self, ctx: UserContext, bill_id: UUID) -> tuple[CreditCardBill, Account]:
        account = await self._session.scalar(
            select(Account)
            .join(CreditCardBill, CreditCardBill.account_id == Account.id)
            .where(
                CreditCardBill.id == bill_id,
                CreditCardBill.user_id == ctx.user_id,
                Account.user_id == ctx.user_id,
            )
            .with_for_update(of=Account)
            .execution_options(populate_existing=True)
        )
        if account is None:
            raise NotFoundError("Credit-card bill not found.")
        # Read mutable bill fields after acquiring the shared account lock.
        bill = await self._session.get(CreditCardBill, bill_id, populate_existing=True)
        assert bill is not None
        return bill, account

    async def _check_overlap(
        self,
        account: Account,
        data: CreditCardBillUpdate | CreditCardBill,
        *,
        exclude_id: UUID | None = None,
    ) -> None:
        query = select(CreditCardBill.id).where(
            CreditCardBill.account_id == account.id,
            CreditCardBill.deleted_at.is_(None),
            or_(
                CreditCardBill.statement_date == data.statement_date,
                (CreditCardBill.period_start <= data.period_end)
                & (CreditCardBill.period_end >= data.period_start),
            ),
        )
        if exclude_id is not None:
            query = query.where(CreditCardBill.id != exclude_id)
        if await self._session.scalar(query.limit(1)) is not None:
            raise ConflictError(
                "This card already has a bill for that statement date or overlapping period.",
                code="credit_card_bill_overlap",
            )

    async def _replay(
        self, ctx: UserContext, key: str, fields: dict[str, Any]
    ) -> CreditCardBill | None:
        bill = await self._session.scalar(
            select(CreditCardBill).where(
                CreditCardBill.user_id == ctx.user_id, CreditCardBill.idempotency_key == key
            )
        )
        if bill is None:
            return None
        original = bill.create_request_hash
        if original is None:
            original = _request_hash({name: getattr(bill, name) for name in fields})
        if original != _request_hash(fields):
            raise ConflictError(
                "This Idempotency-Key was already used for a different bill.",
                code="idempotency_key_reused",
            )
        if bill.deleted_at is not None:
            raise ConflictError(
                "The bill created with this Idempotency-Key was deleted.",
                code="credit_card_bill_deleted",
            )
        return bill
