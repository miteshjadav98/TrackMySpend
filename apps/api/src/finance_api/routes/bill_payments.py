"""Credit-card transfer allocations over HTTP."""

from uuid import UUID

from fastapi import APIRouter

from finance_api.deps import ContainerDep, RequestIdDep, SessionDep, UserContextDep
from finance_core.accounts.bill_payments import (
    BillPaymentService,
    PaymentAllocationRequest,
    PaymentAllocationView,
)

router = APIRouter(prefix="/api/v1/credit-card-bills/payments", tags=["credit-card-bills"])


@router.get("/{transaction_id}/allocations")
async def get_payment_allocations(
    transaction_id: UUID, ctx: UserContextDep, session: SessionDep, container: ContainerDep
) -> PaymentAllocationView:
    return await BillPaymentService(session).get(
        ctx.user_id, transaction_id, ctx.today(container.clock)
    )


@router.put("/{transaction_id}/allocations")
async def replace_payment_allocations(
    transaction_id: UUID,
    body: PaymentAllocationRequest,
    ctx: UserContextDep,
    session: SessionDep,
    container: ContainerDep,
    request_id: RequestIdDep,
) -> PaymentAllocationView:
    view, changed = await BillPaymentService(session).replace(
        ctx.user_id, transaction_id, ctx.today(container.clock), body, request_id=request_id
    )
    if changed:
        await container.generation.bump(ctx.user_id)
    return view


@router.delete("/{transaction_id}/allocations", status_code=204)
async def reset_payment_allocations(
    transaction_id: UUID,
    ctx: UserContextDep,
    session: SessionDep,
    container: ContainerDep,
    request_id: RequestIdDep,
) -> None:
    changed = await BillPaymentService(session).reset(
        ctx.user_id, transaction_id, request_id=request_id
    )
    if changed:
        await container.generation.bump(ctx.user_id)
