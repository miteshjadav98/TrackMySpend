"""Loan reminders and repayment progress over HTTP."""

from uuid import UUID

from fastapi import APIRouter

from finance_api.deps import ContainerDep, RequestIdDep, SessionDep, UserContextDep
from finance_core.accounts.debt_plans import DebtPlanService
from finance_core.accounts.debt_schemas import DebtDueAction, DebtPlanInput, LoanPlanOverview

router = APIRouter(prefix="/api/v1/debt-plans", tags=["debt-plans"])


@router.get("/{account_id}")
async def overview(
    account_id: UUID, ctx: UserContextDep, session: SessionDep, container: ContainerDep
) -> LoanPlanOverview:
    return await DebtPlanService(session, container.clock).overview(ctx, account_id)


@router.put("/{account_id}")
async def replace(
    account_id: UUID,
    body: DebtPlanInput,
    ctx: UserContextDep,
    session: SessionDep,
    container: ContainerDep,
    request_id: RequestIdDep,
) -> LoanPlanOverview:
    view, changed = await DebtPlanService(session, container.clock).replace(
        ctx, account_id, body, request_id=request_id
    )
    if changed:
        await container.generation.bump(ctx.user_id)
    return view


@router.post("/{account_id}/due")
async def move_due(
    account_id: UUID,
    body: DebtDueAction,
    ctx: UserContextDep,
    session: SessionDep,
    container: ContainerDep,
    request_id: RequestIdDep,
) -> LoanPlanOverview:
    view, changed = await DebtPlanService(session, container.clock).move_due(
        ctx, account_id, body, request_id=request_id
    )
    if changed:
        await container.generation.bump(ctx.user_id)
    return view


@router.delete("/{account_id}", status_code=204)
async def delete(
    account_id: UUID,
    ctx: UserContextDep,
    session: SessionDep,
    container: ContainerDep,
    request_id: RequestIdDep,
) -> None:
    if await DebtPlanService(session, container.clock).delete(
        ctx, account_id, request_id=request_id
    ):
        await container.generation.bump(ctx.user_id)
