"""Build an authenticated, read-only MCP app over the MoneyMoney ledger."""

from __future__ import annotations

import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import date
from typing import Annotated
from urllib.parse import urlsplit

from mcp.server import MCPServer
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.provider import AccessToken, TokenVerifier
from mcp.server.auth.settings import AuthSettings
from mcp.server.transport_security import TransportSecuritySettings
from mcp.shared.exceptions import MCPError
from mcp.types import INTERNAL_ERROR, INVALID_PARAMS, ToolAnnotations
from pydantic import AnyHttpUrl, Field
from sqlalchemy.exc import SQLAlchemyError
from starlette.applications import Starlette

from finance_core.cache import RedisClient, UserDataGeneration
from finance_core.clock import Clock, SystemClock
from finance_core.config import Settings
from finance_core.database.engine import create_engine, create_session_factory
from finance_core.dates import MAX_RANGE_DAYS, PeriodKind, resolve_period
from finance_core.errors import NotFoundError
from finance_core.reports.schemas import PeriodView
from finance_core.reports.service import ReportService
from finance_core.schemas import ApiModel, MoneyAmount
from finance_core.users.context import UserContext
from finance_core.users.service import UserService

READ_SCOPE = "reports:read"
MCP_PATH = "/mcp"

type AccountLookup = Callable[[str], Awaitable[uuid.UUID | None]]


class CurrencyTotals(ApiModel):
    """Exact totals within a single currency."""

    currency: str
    income: MoneyAmount
    expense: MoneyAmount
    net: MoneyAmount


class SpendingTotals(ApiModel):
    """A bounded summary of one period without individual ledger entries."""

    period: PeriodView
    base_currency: str
    currencies: list[CurrencyTotals]
    transaction_count: int


class _ExpiringTokenVerifier(TokenVerifier):
    """Require a verified subject and a finite future expiry from the issuer adapter."""

    def __init__(self, verifier: TokenVerifier) -> None:
        self._verifier = verifier

    async def verify_token(self, token: str) -> AccessToken | None:
        verified = await self._verifier.verify_token(token)
        if (
            verified is None
            or not verified.subject
            or verified.expires_at is None
            or verified.expires_at <= time.time()
        ):
            return None
        return verified


def create_mcp_app(
    settings: Settings,
    *,
    issuer_url: AnyHttpUrl,
    resource_url: AnyHttpUrl,
    token_verifier: TokenVerifier,
    resolve_account: AccountLookup,
    clock: Clock | None = None,
) -> Starlette:
    """Opt into MCP with a verifier for the configured issuer and its account links."""
    url = urlsplit(str(resource_url))
    if url.path != MCP_PATH or url.query or url.fragment or url.username is not None:
        raise ValueError("The MCP resource URL must identify the /mcp endpoint.")

    current_clock = clock or SystemClock()
    engine = create_engine(settings)
    sessions = create_session_factory(engine)
    redis = RedisClient.from_settings(settings)
    generation = UserDataGeneration(redis)

    @asynccontextmanager
    async def lifespan(_: MCPServer[None]) -> AsyncIterator[None]:
        try:
            yield
        finally:
            await redis.close()
            await engine.dispose()

    server = MCPServer(
        "MoneyMoney",
        lifespan=lifespan,
        token_verifier=_ExpiringTokenVerifier(token_verifier),
        auth=AuthSettings(
            issuer_url=issuer_url,
            resource_server_url=resource_url,
            required_scopes=[READ_SCOPE],
            validate_token_resource=True,
        ),
    )

    @server.tool(annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False))
    async def spending_summary(
        period: PeriodKind = "this_month",
        month: Annotated[str | None, Field(pattern=r"^\d{4}-\d{2}$")] = None,
        start: date | None = None,
        end: date | None = None,
        days: Annotated[int | None, Field(ge=1, le=MAX_RANGE_DAYS)] = None,
    ) -> SpendingTotals:
        """Read income, spending, and net totals by currency for the connected account."""
        token = get_access_token()
        if token is None or token.subject is None:
            raise MCPError(INVALID_PARAMS, "Connect a MoneyMoney account to read reports.")
        try:
            user_id = await resolve_account(token.subject)
            if user_id is None:
                raise NotFoundError("Account link not found.")
            async with sessions() as session:
                # Use the active-account lookup before building the reporting context.
                profile = (await UserService(session).me(user_id)).profile
                user = UserContext(
                    user_id=user_id,
                    base_currency=profile.base_currency,
                    timezone=profile.timezone,
                    locale=profile.locale,
                    assistant_language=profile.assistant_language,
                )
                try:
                    date_range = resolve_period(
                        period,
                        user.today(current_clock),
                        month=month,
                        start=start.isoformat() if start else None,
                        end=end.isoformat() if end else None,
                        days=days,
                    )
                except ValueError:
                    raise MCPError(INVALID_PARAMS, "Provide a valid reporting period.") from None
                report = await ReportService(
                    session,
                    clock=current_clock,
                    redis=redis,
                    generation=generation,
                    cache_ttl_seconds=settings.cache_summary_ttl_seconds,
                ).summary(user, date_range)
        except NotFoundError:
            raise MCPError(
                INVALID_PARAMS, "Connect a MoneyMoney account to read reports."
            ) from None
        except SQLAlchemyError:
            raise MCPError(
                INTERNAL_ERROR, "Reports are temporarily unavailable. Try again."
            ) from None

        return SpendingTotals(
            period=report.period,
            base_currency=report.base_currency,
            currencies=[
                CurrencyTotals(
                    currency=row.currency, income=row.income, expense=row.expense, net=row.net
                )
                for row in report.currencies
            ],
            transaction_count=report.transaction_count,
        )

    return server.streamable_http_app(
        streamable_http_path=MCP_PATH,
        json_response=True,
        stateless_http=True,
        max_request_body_size=16_384,
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=[url.netloc],
        ),
    )
