"""Credit-card statement obligations over HTTP."""

from typing import Annotated

from fastapi import APIRouter, Header, Response

from finance_api.deps import ContainerDep, RequestIdDep, SessionDep, UserContextDep
from finance_core.accounts.bill_schemas import CreditCardBillCreate, CreditCardBillView
from finance_core.accounts.bills import CreditCardBillService

router = APIRouter(prefix="/api/v1/credit-card-bills", tags=["credit-card-bills"])


@router.get("")
async def list_bills(
    ctx: UserContextDep, session: SessionDep, container: ContainerDep
) -> list[CreditCardBillView]:
    return await CreditCardBillService(session, container.clock).list_bills(ctx)


@router.post("", status_code=201, responses={200: {"model": CreditCardBillView}})
async def create_bill(
    body: CreditCardBillCreate,
    response: Response,
    ctx: UserContextDep,
    session: SessionDep,
    container: ContainerDep,
    request_id: RequestIdDep,
    idempotency_key: Annotated[str | None, Header(pattern=r"^[A-Za-z0-9._:-]{8,80}$")] = None,
) -> CreditCardBillView:
    bill, created = await CreditCardBillService(session, container.clock).create(
        ctx, body, idempotency_key=idempotency_key, request_id=request_id
    )
    if created:
        await container.generation.bump(ctx.user_id)
    else:
        response.status_code = 200
    return bill
