"""Exercise the read-only tool through the official MCP client and local HTTP transport."""

from __future__ import annotations

import asyncio
import socket
import time
import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Any

import httpx
import httpx2
import pytest
import uvicorn
from mcp import Client, MCPError
from mcp.client.streamable_http import streamable_http_client
from mcp.server.auth.provider import AccessToken, TokenVerifier
from pydantic import AnyHttpUrl
from starlette.applications import Starlette

from finance_core.clock import FixedClock
from finance_core.config import Settings
from finance_mcp.server import READ_SCOPE, create_mcp_app
from tests.conftest import register

ISSUER = "https://issuer.example.test/"
SUMMARY = "/api/v1/reports/summary"


class SyntheticVerifier(TokenVerifier):
    """Simulate an issuer that verified these test tokens without external calls."""

    def __init__(self, resource: str) -> None:
        self.resource = resource

    async def verify_token(self, token: str) -> AccessToken | None:
        if token == "invalid":
            return None
        lifetime = -60 if token == "expired" else 60
        return AccessToken(
            token=token,
            subject=token,
            client_id="test-client",
            scopes=[] if token == "no-scope" else [READ_SCOPE],
            expires_at=None if token == "no-expiry" else int(time.time()) + lifetime,
            resource="https://other.example.test/mcp"
            if token == "wrong-audience"
            else self.resource,
        )


@asynccontextmanager
async def serve_mcp(make_app: Callable[[str], Starlette]) -> AsyncIterator[str]:
    """Start an MCP app on an ephemeral loopback port."""
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        origin = f"http://127.0.0.1:{listener.getsockname()[1]}"
        endpoint = f"{origin}/mcp"
        server = uvicorn.Server(uvicorn.Config(make_app(endpoint), log_config=None, ws="none"))
        task = asyncio.create_task(server.serve(sockets=[listener]))
        try:
            async with asyncio.timeout(5):
                while not server.started:
                    if task.done():
                        task.result()
                        raise RuntimeError("The local MCP server did not start.")
                    await asyncio.sleep(0.01)
            yield endpoint
        finally:
            server.should_exit = True
            await task


@pytest.fixture
async def mcp_endpoint(
    settings: Settings, clock: FixedClock
) -> AsyncIterator[tuple[str, dict[str, uuid.UUID]]]:
    links: dict[str, uuid.UUID] = {}

    async def lookup(subject: str) -> uuid.UUID | None:
        return links.get(subject)

    async with serve_mcp(
        lambda endpoint: create_mcp_app(
            settings,
            issuer_url=AnyHttpUrl(ISSUER),
            resource_url=AnyHttpUrl(endpoint),
            token_verifier=SyntheticVerifier(endpoint),
            resolve_account=lookup,
            clock=clock,
        )
    ) as endpoint:
        yield endpoint, links


@asynccontextmanager
async def _mcp_client(endpoint: str, token: str) -> AsyncIterator[Client]:
    async with (
        httpx2.AsyncClient(headers={"Authorization": f"Bearer {token}"}) as http,
        Client(streamable_http_client(endpoint, http_client=http)) as client,
    ):
        yield client


async def _record(client: httpx.AsyncClient, amount: str, **fields: str) -> None:
    response = await client.post(
        "/api/v1/transactions", json={"type": "expense", "amount": amount, **fields}
    )
    assert response.status_code == 201, response.text


async def test_mcp_summary_matches_web_totals_and_keeps_two_users_isolated(
    client: httpx.AsyncClient,
    make_client: Any,
    mcp_endpoint: tuple[str, dict[str, uuid.UUID]],
) -> None:
    endpoint, links = mcp_endpoint
    other = make_client()
    links["first"] = uuid.UUID((await register(client))["user"]["id"])
    links["second"] = uuid.UUID((await register(other))["user"]["id"])
    assert (await client.post("/mcp", json={})).status_code == 404
    response = await other.patch("/api/v1/me/profile", json={"timezone": "America/Los_Angeles"})
    assert response.status_code == 200, response.text

    await _record(client, "123.45", occurredOn="2026-10-24")
    await _record(client, "18.25", currency="USD", occurredOn="2026-10-24")
    await _record(client, "80.00", type="income", occurredOn="2026-10-24")
    await _record(other, "999", occurredOn="2026-10-23")

    async with _mcp_client(endpoint, "first") as first, _mcp_client(endpoint, "second") as second:
        [tool] = (await first.list_tools()).tools
        assert tool.name == "spending_summary"
        assert tool.annotations and tool.annotations.read_only_hint
        assert "user_id" not in tool.input_schema["properties"]
        first_result, second_result = await asyncio.gather(
            first.call_tool(tool.name, {"period": "today"}),
            second.call_tool(tool.name, {"period": "today"}),
        )
        with pytest.raises(MCPError, match="Provide a valid reporting period"):
            await first.call_tool(tool.name, {"period": "range", "start": "2026-10-24"})
    for result, web, expected_end, expense in (
        (first_result, client, "2026-10-24", [12_345, 1_825]),
        (second_result, other, "2026-10-23", [99_900]),
    ):
        assert not result.is_error and result.structured_content
        totals = result.structured_content
        rest = (await web.get(SUMMARY, params={"period": "today"})).json()
        assert totals["period"] == rest["period"]
        assert totals["period"]["end"] == expected_end
        assert totals["transactionCount"] == rest["transactionCount"]
        assert totals["currencies"] == [
            {key: row[key] for key in ("currency", "expense", "income", "net")}
            for row in rest["currencies"]
        ]
        assert [row["expense"]["amountMinor"] for row in totals["currencies"]] == expense


async def test_mcp_requires_scoped_tokens_and_rejects_unlinked_accounts(
    mcp_endpoint: tuple[str, dict[str, uuid.UUID]],
) -> None:
    endpoint, _ = mcp_endpoint
    async with httpx.AsyncClient() as http:
        for token, status in (
            (None, 401),
            ("invalid", 401),
            ("expired", 401),
            ("no-expiry", 401),
            ("wrong-audience", 401),
            ("no-scope", 403),
        ):
            headers = {"Authorization": f"Bearer {token}"} if token else {}
            response = await http.post(endpoint, json={}, headers=headers)
            assert response.status_code == status, response.text
        origin = endpoint.removesuffix("/mcp")
        metadata_url = f"{origin}/.well-known/oauth-protected-resource/mcp"
        unauthorized = await http.post(endpoint, json={})
        assert f'resource_metadata="{metadata_url}"' in unauthorized.headers["www-authenticate"]
        metadata = (await http.get(metadata_url)).json()
        assert metadata["resource"] == endpoint
        assert metadata["authorization_servers"] == [ISSUER]
        assert metadata["scopes_supported"] == [READ_SCOPE]

    async with _mcp_client(endpoint, "unlinked") as mcp:
        with pytest.raises(MCPError, match="Connect a MoneyMoney account"):
            await mcp.call_tool("spending_summary", {})
