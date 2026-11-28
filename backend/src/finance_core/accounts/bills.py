"""Record and read credit-card statement obligations independently of the ledger."""

from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from finance_core.accounts.bill_schemas import CreditCardBillCreate, CreditCardBillView
from finance_core.accounts.models import Account, CreditCardBill
from finance_core.audit.service import record_audit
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


def _view(bill: CreditCardBill, currency: str, locale: str, today: date) -> CreditCardBillView:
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
        status="overdue" if bill.due_date < today else "open",
    )


class CreditCardBillService:
    def __init__(self, session: AsyncSession, clock: Clock) -> None:
        self._session = session
        self._clock = clock

    async def list_bills(self, ctx: UserContext) -> list[CreditCardBillView]:
        rows = await self._session.execute(
            select(CreditCardBill, Account.currency)
            .join(Account, Account.id == CreditCardBill.account_id)
            .where(CreditCardBill.user_id == ctx.user_id)
            .order_by(CreditCardBill.due_date, CreditCardBill.id)
        )
        today = ctx.today(self._clock)
        return [_view(bill, currency, ctx.locale, today) for bill, currency in rows]

    async def create(
        self,
        ctx: UserContext,
        data: CreditCardBillCreate,
        *,
        idempotency_key: str | None,
        request_id: str | None,
    ) -> tuple[CreditCardBillView, bool]:
        # The account lock also serializes competing bill periods and account-kind changes.
        account = await self._session.scalar(
            select(Account)
            .where(Account.id == data.account_id, Account.user_id == ctx.user_id)
            .with_for_update()
        )
        if account is None:
            raise NotFoundError("Account not found.")
        if account.kind != "credit_card":
            raise ValidationFailedError(
                "Choose a credit-card account.", details={"field": "accountId"}
            )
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

        fields = {
            "account_id": account.id,
            "period_start": data.period_start,
            "period_end": data.period_end,
            "statement_date": data.statement_date,
            "due_date": data.due_date,
            "total_minor": total,
            "minimum_minor": minimum,
        }
        today = ctx.today(self._clock)
        if idempotency_key is not None:
            replay = await self._replay(ctx, idempotency_key, fields)
            if replay is not None:
                return _view(replay, account.currency, ctx.locale, today), False

        existing = await self._session.scalar(
            select(CreditCardBill.id).where(
                CreditCardBill.account_id == account.id,
                or_(
                    CreditCardBill.statement_date == data.statement_date,
                    (CreditCardBill.period_start <= data.period_end)
                    & (CreditCardBill.period_end >= data.period_start),
                ),
            )
        )
        if existing is not None:
            raise ConflictError(
                "This card already has a bill for that statement date or overlapping period.",
                code="credit_card_bill_overlap",
            )

        bill = await self._session.scalar(
            insert(CreditCardBill)
            .values(**fields, id=uuid7(), user_id=ctx.user_id, idempotency_key=idempotency_key)
            .on_conflict_do_nothing(index_elements=["user_id", "idempotency_key"])
            .returning(CreditCardBill)
        )
        if bill is None:
            assert idempotency_key is not None
            replay = await self._replay(ctx, idempotency_key, fields)
            assert replay is not None
            return _view(replay, account.currency, ctx.locale, today), False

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
        await self._session.commit()
        return _view(bill, account.currency, ctx.locale, today), True

    async def _replay(
        self, ctx: UserContext, key: str, fields: dict[str, Any]
    ) -> CreditCardBill | None:
        bill = await self._session.scalar(
            select(CreditCardBill).where(
                CreditCardBill.user_id == ctx.user_id, CreditCardBill.idempotency_key == key
            )
        )
        if bill is not None and any(
            getattr(bill, field) != value for field, value in fields.items()
        ):
            raise ConflictError(
                "This Idempotency-Key was already used for a different bill.",
                code="idempotency_key_reused",
            )
        return bill
