# ruff: noqa: T201
"""Measure balance and ledger reads for an account with 100,000 synthetic movements.

Use a separately migrated moneymoney_bench_phase6 database. The fixture transaction
is rolled back, and no Redis instance is used by the benchmark.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import platform
import statistics
import time
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession

from finance_core.accounts.balances import AccountBalanceService
from finance_core.clock import FixedClock
from finance_core.database.engine import create_engine, create_session_factory
from finance_core.schemas import ApiModel
from finance_core.users.context import UserContext
from tests.conftest import make_settings

_DATABASE = "moneymoney_bench_phase6"
_MOVEMENTS = 100_000
_ANCHOR = 500_000_000
_FIRST_DAY = date(2021, 11, 21)
_DAYS = 1830
_SAMPLES = 20
_PAGE_SIZE = 50


async def _seed(
    session: AsyncSession, user: uuid.UUID, account: uuid.UUID, transfer_peer: uuid.UUID
) -> None:
    await session.execute(
        text("""
            INSERT INTO identity.users (id, email, display_name, status)
            VALUES (:user, :email, 'Account benchmark', 'active')
        """),
        {"user": user, "email": f"{user}@benchmark.test"},
    )
    await session.execute(
        text("""
            INSERT INTO ledger.accounts (
                id, user_id, name, kind, currency, is_archived, anchor_minor, anchor_date
            )
            VALUES (:account, :user, 'Primary bank', 'bank', 'INR', false, :anchor, :first_day),
                   (:peer, :user, 'Transfer peer', 'bank', 'INR', false, NULL, NULL)
        """),
        {
            "account": account,
            "peer": transfer_peer,
            "user": user,
            "anchor": _ANCHOR,
            "first_day": _FIRST_DAY,
        },
    )
    await session.execute(
        text("""
            INSERT INTO ledger.transactions (
                id, user_id, type, amount_minor, currency, occurred_on,
                account_id, to_account_id, source, version
            )
            SELECT gen_random_uuid(), :user,
                   CASE WHEN n % 10 IN (1, 2) THEN 'transfer'
                        WHEN n % 10 = 0 THEN 'income' ELSE 'expense' END,
                   100 + n % 5000, 'INR', CAST(:first_day AS date) + n % :days,
                   CASE WHEN n % 10 = 1 THEN :peer ELSE :account END,
                   CASE WHEN n % 10 = 1 THEN :account WHEN n % 10 = 2 THEN :peer END,
                   'manual', 1
            FROM generate_series(1, :movements) AS n
        """),
        {
            "account": account,
            "peer": transfer_peer,
            "user": user,
            "first_day": _FIRST_DAY,
            "days": _DAYS,
            "movements": _MOVEMENTS,
        },
    )
    # Give Postgres the fixture's cardinalities before timing the service queries.
    await session.execute(text("ANALYZE ledger.accounts, ledger.transactions"))


async def _measure[T: ApiModel](
    operation: str, read: Callable[[], Awaitable[T]]
) -> tuple[T, dict[str, Any]]:
    samples: list[float] = []
    result = await read()  # Establish the query and Pydantic formatting before timed samples.
    for _ in range(_SAMPLES):
        started = time.perf_counter()
        result = await read()
        serialized = result.model_dump_json().encode("utf-8")
        samples.append((time.perf_counter() - started) * 1000)
    return result, {
        "operation": operation,
        "samples": len(samples),
        "p50Ms": round(statistics.median(samples), 2),
        "p95Ms": round(statistics.quantiles(samples, n=20, method="inclusive")[18], 2),
        "maxMs": round(max(samples), 2),
        "jsonBytes": len(serialized),
    }


async def benchmark() -> dict[str, Any]:
    settings = make_settings()
    url = make_url(settings.sqlalchemy_url)
    if url.database != _DATABASE or url.host not in ("localhost", "127.0.0.1", "::1"):
        raise ValueError(f"Benchmark requires the isolated local {_DATABASE} database")
    engine = create_engine(settings)
    user, account, transfer_peer = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    ctx = UserContext(user, "INR", "Asia/Kolkata", "en-IN")
    clock = FixedClock(datetime(2026, 11, 24, 6, tzinfo=UTC))
    expected = _ANCHOR + sum(
        (100 + n % 5_000) * (1 if n % 10 in (0, 1) else -1) for n in range(1, _MOVEMENTS + 1)
    )
    results: list[dict[str, Any]] = []
    try:
        async with create_session_factory(engine)() as session:
            postgres = await session.scalar(text("SHOW server_version"))
            try:
                await _seed(session, user, account, transfer_peer)
                service = AccountBalanceService(session, clock)
                balance, timing = await _measure(
                    "single_account_balance", lambda: service.one(ctx, account)
                )
                assert balance.balance is not None and balance.balance.amount_minor == expected
                results.append(timing)
                overview, timing = await _measure(
                    "accounts_overview", lambda: service.overview(ctx)
                )
                [position] = overview.positions
                assert position.assets.amount_minor == expected
                assert [excluded.id for excluded in position.excluded_accounts] == [transfer_peer]
                results.append(timing)

                first_page_ids: set[uuid.UUID] = set()
                for offset in (0, _PAGE_SIZE, _MOVEMENTS // 2, _MOVEMENTS - _PAGE_SIZE):
                    page, timing = await _measure(
                        "account_ledger_page",
                        lambda offset=offset: service.ledger(ctx, account, _PAGE_SIZE, offset),
                    )
                    assert len(page.items) == _PAGE_SIZE
                    next_offset = offset + _PAGE_SIZE
                    assert page.next_offset == (next_offset if next_offset < _MOVEMENTS else None)
                    page_ids = {movement.source_id for movement in page.items}
                    assert len(page_ids) == _PAGE_SIZE
                    if offset == 0:
                        first_page_ids = page_ids
                        assert page.items[0].balance_after is not None
                        assert page.items[0].balance_after.amount_minor == expected
                    else:
                        assert first_page_ids.isdisjoint(page_ids)
                    if next_offset == _MOVEMENTS:
                        oldest = page.items[-1]
                        assert oldest.balance_after is not None
                        assert (
                            oldest.balance_after.amount_minor
                            == _ANCHOR + oldest.cash_effect.amount_minor
                        )
                    results.append({**timing, "pageOffset": offset, "pageRows": len(page.items)})
            finally:
                await session.rollback()
    finally:
        await engine.dispose()
    return {
        "recordedAt": datetime.now(UTC).isoformat(),
        "fixtureToday": ctx.today(clock).isoformat(),
        "syntheticMovements": _MOVEMENTS,
        "postgresVersion": postgres,
        "host": f"{platform.system()} {platform.machine()}",
        "cache": "Redis bypassed. Postgres and OS buffers retained. One warm-up per operation.",
        "timing": "Direct service query, money formatting and JSON serialization",
        "distribution": "Five years, INR, 70% expenses, 10% income, 20% transfers",
        "expectedBalanceMinor": expected,
        "targetP95Ms": 1000,
        "results": results,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = asyncio.run(benchmark())
    serialized = json.dumps(result, indent=2) + "\n"
    args.output.write_text(serialized)
    print(serialized, end="")
    if any(item["p95Ms"] >= result["targetP95Ms"] for item in result["results"]):
        raise SystemExit("Account read p95 exceeded the one-second target")


if __name__ == "__main__":
    main()
