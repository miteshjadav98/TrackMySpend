"""Read unpaid obligations for a selection of the user's active accounts."""

from collections.abc import Sequence

from sqlalchemy.ext.asyncio import AsyncSession

from finance_core.accounts.bills import CreditCardBillService
from finance_core.accounts.debt_plans import DebtPlanService
from finance_core.accounts.schemas import AccountObligations, AccountView
from finance_core.clock import Clock
from finance_core.users.context import UserContext


async def list_obligations(
    session: AsyncSession, clock: Clock, ctx: UserContext, accounts: Sequence[AccountView]
) -> AccountObligations:
    card_ids = {account.id for account in accounts if account.kind == "credit_card"}
    bills = await CreditCardBillService(session, clock).list_bills(ctx) if card_ids else []
    loans = DebtPlanService(session, clock)
    loan_plans = await loans.unpaid_plans(
        ctx, {account.id for account in accounts if account.kind == "loan"}
    )
    return AccountObligations(
        card_bills=[
            bill for bill in bills if bill.account_id in card_ids and bill.status != "paid"
        ],
        loan_plans=loan_plans,
    )
