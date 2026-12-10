"""Allocate existing credit-card repayments and apply explicit user corrections."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from heapq import heappop, heappush
from uuid import UUID

from pydantic import Field
from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from finance_core.accounts.bill_payment_models import BillPaymentOverride
from finance_core.accounts.models import Account, CreditCardBill
from finance_core.audit.service import record_audit
from finance_core.errors import ConflictError, NotFoundError, ValidationFailedError
from finance_core.schemas import ApiInput, ApiModel
from finance_core.transactions.models import Transaction


class PaymentAllocation(ApiInput):
    """An exact payment contribution to one bill."""

    bill_id: UUID
    amount_minor: int = Field(gt=0, strict=True)


class PaymentAllocationRequest(ApiInput):
    """The complete desired allocation of a transfer, with the remainder unallocated."""

    allocations: list[PaymentAllocation]


class PaymentAllocationView(ApiModel):
    """The repayment's allocation as computed from the current ledger."""

    allocations: list[PaymentAllocation]


@dataclass(frozen=True)
class _Payment:
    id: UUID
    occurred_on: date
    amount_minor: int
    override: dict[str, int] | None


class _AllocationState:
    def __init__(self) -> None:
        self.bill_totals: dict[UUID, int] = defaultdict(int)
        self.manual_totals: dict[UUID, int] = defaultdict(int)
        self.transfers: dict[UUID, list[PaymentAllocation]] = defaultdict(list)

    def add(self, transfer_id: UUID, bill_id: UUID, amount: int) -> None:
        if amount:
            self.bill_totals[bill_id] += amount
            self.transfers[transfer_id].append(
                PaymentAllocation(bill_id=bill_id, amount_minor=amount)
            )


def _bill_priority(bill: CreditCardBill) -> tuple[date, UUID]:
    return bill.due_date, bill.id


def _allocate(
    bills: list[CreditCardBill],
    payments: list[_Payment],
    state: _AllocationState,
) -> None:
    by_id = {str(bill.id): bill for bill in bills}
    # Reserve manual contributions first, so automatic allocations cannot consume them.
    # After any bill or payment shrinks, earlier transfers keep priority.
    for payment in payments:
        if payment.override is None:
            continue
        eligible = sorted(
            (
                by_id[bill_id]
                for bill_id in payment.override
                if bill_id in by_id and by_id[bill_id].statement_date <= payment.occurred_on
            ),
            key=_bill_priority,
        )
        available = payment.amount_minor
        for bill in eligible:
            amount = min(
                available,
                bill.total_minor - state.bill_totals[bill.id],
                payment.override[str(bill.id)],
            )
            state.add(payment.id, bill.id, amount)
            state.manual_totals[bill.id] += amount
            available -= amount

    # Only issued bills join the FIFO queue. A pre-statement or excess repayment stays
    # unallocated, even if another bill is recorded later with a newer statement date.
    waiting = iter(sorted(bills, key=lambda bill: (bill.statement_date, bill.id)))
    next_bill = next(waiting, None)
    ready: list[tuple[date, UUID, CreditCardBill]] = []
    for payment in payments:
        if payment.override is not None:
            continue
        while next_bill is not None and next_bill.statement_date <= payment.occurred_on:
            heappush(ready, (*_bill_priority(next_bill), next_bill))
            next_bill = next(waiting, None)
        available = payment.amount_minor
        while available and ready:
            bill = ready[0][2]
            remaining = bill.total_minor - state.bill_totals[bill.id]
            amount = min(available, remaining)
            state.add(payment.id, bill.id, amount)
            available -= amount
            if amount == remaining:
                heappop(ready)


async def _snapshot(
    session: AsyncSession,
    user_id: UUID,
    today: date,
    *,
    account_id: UUID | None = None,
    ignore_override: UUID | None = None,
) -> tuple[list[tuple[CreditCardBill, str]], _AllocationState]:
    # One SELECT sees the old state or the new state of each concurrent write in full.
    bills = select(CreditCardBill).where(
        CreditCardBill.user_id == user_id, CreditCardBill.deleted_at.is_(None)
    )
    if account_id is not None:
        bills = bills.where(CreditCardBill.account_id == account_id)
    card_ids = bills.with_only_columns(CreditCardBill.account_id)
    payments = (
        select(
            Transaction.to_account_id,
            Transaction.currency,
            func.jsonb_agg(
                func.jsonb_build_array(
                    Transaction.id,
                    Transaction.occurred_on,
                    Transaction.amount_minor,
                    BillPaymentOverride.amounts,
                )
            ).label("items"),
        )
        .outerjoin(
            BillPaymentOverride,
            (BillPaymentOverride.transaction_id == Transaction.id)
            & (BillPaymentOverride.account_id == Transaction.to_account_id),
        )
        .where(
            Transaction.user_id == user_id,
            Transaction.type == "transfer",
            Transaction.deleted_at.is_(None),
            Transaction.occurred_on <= today,
            Transaction.to_account_id.in_(card_ids),
        )
        .group_by(Transaction.to_account_id, Transaction.currency)
        .subquery()
    )
    bill_order = (CreditCardBill.due_date, CreditCardBill.id)
    first_for_card = (
        func.row_number().over(partition_by=CreditCardBill.account_id, order_by=bill_order) == 1
    )
    results = await session.execute(
        bills.add_columns(Account.currency, case((first_for_card, payments.c["items"])))
        .join(Account, Account.id == CreditCardBill.account_id)
        .outerjoin(
            payments,
            (payments.c.to_account_id == Account.id) & (payments.c.currency == Account.currency),
        )
        .order_by(*bill_order)
    )
    rows: list[tuple[CreditCardBill, str]] = []
    card_bills: dict[UUID, list[CreditCardBill]] = defaultdict(list)
    card_payments: dict[UUID, list[_Payment]] = {}
    for bill, currency, items in results:
        rows.append((bill, currency))
        card_bills[bill.account_id].append(bill)
        if bill.account_id not in card_payments:
            decoded = []
            for raw_id, occurred_on, amount, override in items or []:
                transfer_id = UUID(raw_id)
                decoded.append(
                    _Payment(
                        transfer_id,
                        date.fromisoformat(occurred_on),
                        amount,
                        None if transfer_id == ignore_override else override,
                    )
                )
            card_payments[bill.account_id] = sorted(
                decoded, key=lambda payment: (payment.occurred_on, payment.id)
            )
    state = _AllocationState()
    for card_id, obligations in card_bills.items():
        _allocate(obligations, card_payments[card_id], state)
    return rows, state


async def bill_payment_state(
    session: AsyncSession, user_id: UUID, today: date
) -> list[tuple[CreditCardBill, str, int]]:
    """Read the user's live bills and computed paid amounts in due-date order."""
    rows, state = await _snapshot(session, user_id, today)
    return [(bill, currency, state.bill_totals[bill.id]) for bill, currency in rows]


class BillPaymentService:
    """Read card payment links and replace or reset an explicit allocation."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def _payment(
        self, user_id: UUID, transaction_id: UUID, *, lock: bool = False
    ) -> tuple[Transaction, UUID]:
        query = (
            select(Transaction, Account.id)
            .join(Account, Account.id == Transaction.to_account_id)
            .where(
                Transaction.id == transaction_id,
                Transaction.user_id == user_id,
                Transaction.type == "transfer",
                Transaction.deleted_at.is_(None),
                Account.user_id == user_id,
                Account.kind == "credit_card",
                Account.currency == Transaction.currency,
            )
        )
        if lock:
            # Bill edits and corrections use the same account lock. Lock the transfer
            # after the account, then recheck the destination and eligibility.
            card_id = await self._session.scalar(
                query.with_only_columns(Account.id).with_for_update(of=Account)
            )
            if card_id is None:
                raise NotFoundError("Card payment not found.")
            query = query.where(Account.id == card_id).with_for_update(of=Transaction)
        else:
            # Keep the transfer's destination stable until the following snapshot.
            query = query.with_for_update(read=True, of=Transaction)
        result = (await self._session.execute(query)).one_or_none()
        if result is None:
            raise NotFoundError("Card payment not found.")
        return result[0], result[1]

    async def get(self, user_id: UUID, transaction_id: UUID, today: date) -> PaymentAllocationView:
        _, account_id = await self._payment(user_id, transaction_id)
        _, state = await _snapshot(self._session, user_id, today, account_id=account_id)
        return PaymentAllocationView(allocations=state.transfers[transaction_id])

    async def replace(
        self,
        user_id: UUID,
        transaction_id: UUID,
        today: date,
        request: PaymentAllocationRequest,
        *,
        request_id: str | None,
    ) -> tuple[PaymentAllocationView, bool]:
        payment, account_id = await self._payment(user_id, transaction_id, lock=True)
        amounts = {str(item.bill_id): item.amount_minor for item in request.allocations}
        if len(amounts) != len(request.allocations):
            raise ValidationFailedError("A bill may appear only once in an allocation.")
        if sum(amounts.values()) > payment.amount_minor:
            raise ValidationFailedError("Allocations cannot exceed the transfer amount.")
        if payment.occurred_on > today:
            raise ValidationFailedError("Only payments dated through today can be allocated.")

        existing = await self._session.get(BillPaymentOverride, transaction_id)
        if (
            existing is not None
            and existing.account_id == account_id
            and existing.amounts == amounts
        ):
            _, state = await _snapshot(self._session, user_id, today, account_id=account_id)
            return PaymentAllocationView(allocations=state.transfers[transaction_id]), False

        rows, state = await _snapshot(
            self._session, user_id, today, account_id=account_id, ignore_override=transaction_id
        )
        eligible = {
            str(bill.id): bill for bill, _ in rows if bill.statement_date <= payment.occurred_on
        }
        for bill_id, amount in amounts.items():
            bill = eligible.get(bill_id)
            if bill is None:
                raise ValidationFailedError(
                    "Choose a bill issued for this card on or before the payment date."
                )
            if amount > bill.total_minor - state.manual_totals[bill.id]:
                raise ConflictError(
                    "This allocation would exceed the bill's total due.",
                    code="bill_payment_overallocated",
                )

        previous = existing.amounts if existing is not None else None
        if existing is None:
            self._session.add(
                BillPaymentOverride(
                    transaction_id=transaction_id, account_id=account_id, amounts=amounts
                )
            )
        else:
            existing.account_id = account_id
            existing.amounts = amounts
        record_audit(
            self._session,
            user_id=user_id,
            actor="user",
            action="credit_card_bill.payment_allocations_replaced",
            entity_type="transaction",
            entity_id=transaction_id,
            data={"before": previous, "after": amounts},
            request_id=request_id,
        )
        await self._session.flush()
        _, state = await _snapshot(self._session, user_id, today, account_id=account_id)
        view = PaymentAllocationView(allocations=state.transfers[transaction_id])
        await self._session.commit()
        return view, True

    async def reset(self, user_id: UUID, transaction_id: UUID, *, request_id: str | None) -> bool:
        await self._payment(user_id, transaction_id, lock=True)
        existing = await self._session.get(BillPaymentOverride, transaction_id)
        if existing is None:
            return False
        await self._session.delete(existing)
        record_audit(
            self._session,
            user_id=user_id,
            actor="user",
            action="credit_card_bill.payment_allocations_reset",
            entity_type="transaction",
            entity_id=transaction_id,
            data={"before": existing.amounts},
            request_id=request_id,
        )
        await self._session.commit()
        return True
