"""Opt-in loopback OAuth consent and revocation test against a real Keycloak issuer."""

from __future__ import annotations

import asyncio
import json
import os
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
from secrets import token_urlsafe
from typing import Any
from urllib.parse import parse_qs, urljoin, urlparse

import httpx
import httpx2
import pytest
from mcp import Client, MCPError
from mcp.client.auth import OAuthClientProvider
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.auth import (
    AuthorizationCodeResult,
    OAuthClientInformationFull,
    OAuthClientMetadata,
    OAuthToken,
)
from pydantic import AnyHttpUrl, SecretStr

from finance_core.config import Settings
from finance_mcp.pilot import McpPilotSettings, create_pilot_app
from finance_mcp.server import READ_SCOPE
from tests.conftest import register
from tests.integration.test_mcp_reports import _record, serve_mcp

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_LIVE_MCP_OAUTH") != "1",
    reason="set RUN_LIVE_MCP_OAUTH=1 to start the local Keycloak container",
)

_IMAGE = "quay.io/keycloak/keycloak:26.8.2"
_REALM = "moneymoney"
_CLIENT = "moneymoney-mcp-smoke"
_AUDIENCE = "moneymoney-reports"
_REDIRECT = "http://127.0.0.1:18185/callback"
_CONSENT = "Read MoneyMoney spending summaries"


def _realm(subject: str, password: str, secret: str) -> dict[str, Any]:
    return {
        "realm": _REALM,
        "enabled": True,
        "sslRequired": "none",
        "users": [
            {
                "id": subject,
                "username": "synthetic-mcp-user",
                "enabled": True,
                "firstName": "Synthetic",
                "lastName": "User",
                "email": "synthetic-mcp-user@example.test",
                "emailVerified": True,
                "credentials": [{"type": "password", "value": password, "temporary": False}],
            }
        ],
        "clientScopes": [
            {
                "name": READ_SCOPE,
                "protocol": "openid-connect",
                "attributes": {
                    "display.on.consent.screen": "true",
                    "consent.screen.text": _CONSENT,
                    "include.in.token.scope": "true",
                },
                "protocolMappers": [
                    {
                        "name": "report audience",
                        "protocol": "openid-connect",
                        "protocolMapper": "oidc-audience-mapper",
                        "config": {
                            "included.client.audience": _AUDIENCE,
                            "access.token.claim": "true",
                            "id.token.claim": "false",
                            "introspection.token.claim": "true",
                        },
                    }
                ],
            }
        ],
        "clients": [
            {
                "clientId": _AUDIENCE,
                "protocol": "openid-connect",
                "enabled": True,
                "clientAuthenticatorType": "client-secret",
                "secret": secret,
                "standardFlowEnabled": False,
                "directAccessGrantsEnabled": False,
            },
            {
                "clientId": _CLIENT,
                "name": "MoneyMoney MCP smoke test",
                "protocol": "openid-connect",
                "enabled": True,
                "publicClient": True,
                "standardFlowEnabled": True,
                "directAccessGrantsEnabled": False,
                "consentRequired": True,
                "redirectUris": [_REDIRECT],
                "attributes": {"pkce.code.challenge.method": "S256"},
                "optionalClientScopes": [READ_SCOPE],
                "protocolMappers": [
                    {
                        "name": "account subject",
                        "protocol": "openid-connect",
                        "protocolMapper": "oidc-sub-mapper",
                        "config": {
                            "access.token.claim": "true",
                            "introspection.token.claim": "true",
                        },
                    }
                ],
            },
        ],
    }


async def _docker(*args: str) -> str:
    proc = await asyncio.create_subprocess_exec(
        "docker", *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
    )
    output, error = await proc.communicate()
    if proc.returncode:
        raise RuntimeError(f"Docker {args[0]} exited with code {proc.returncode}: {error.decode()}")
    return output.decode().strip()


@asynccontextmanager
async def _keycloak(realm_file: Path) -> AsyncIterator[str]:
    container = await _docker(
        "run",
        "--rm",
        "-d",
        "-p",
        "127.0.0.1::8080",
        "-v",
        f"{realm_file}:/opt/keycloak/data/import/moneymoney-realm.json:ro",
        _IMAGE,
        "start-dev",
        "--import-realm",
    )
    try:
        address = await _docker("port", container, "8080/tcp")
        issuer = f"http://{address}/realms/{_REALM}"
        async with httpx.AsyncClient(timeout=1.0, trust_env=False) as client:
            async with asyncio.timeout(45):
                while True:
                    try:
                        metadata = await client.get(f"{issuer}/.well-known/openid-configuration")
                        if metadata.is_success:
                            assert metadata.json()["issuer"] == issuer
                            break
                    except httpx.RequestError:
                        pass
                    await asyncio.sleep(0.25)
        yield issuer
    finally:
        await _docker("stop", "-t", "2", container)


class _FormActions(HTMLParser):
    """Collect form actions and hidden form values from the Keycloak pages."""

    def __init__(self, body: str) -> None:
        super().__init__()
        self.actions: list[str] = []
        self.hidden: dict[str, str] = {}
        self.text: list[str] = []
        self.feed(body)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        if tag == "form" and (action := values.get("action")):
            self.actions.append(action)
        if tag == "input" and values.get("type") == "hidden":
            name, value = values.get("name"), values.get("value")
            if name and value is not None:
                self.hidden[name] = value

    def handle_data(self, data: str) -> None:
        if data.strip():
            self.text.append(data.strip())


@dataclass
class _MemoryTokens:
    """Pre-registered public client and in-memory token storage for one test."""

    client: OAuthClientInformationFull
    tokens: OAuthToken | None = None

    async def get_tokens(self) -> OAuthToken | None:
        return self.tokens

    async def set_tokens(self, tokens: OAuthToken) -> None:
        self.tokens = tokens

    async def get_client_info(self) -> OAuthClientInformationFull:
        return self.client

    async def set_client_info(self, client_info: OAuthClientInformationFull) -> None:
        self.client = client_info


@asynccontextmanager
async def _authorized_client(endpoint: str, issuer: str, password: str) -> AsyncIterator[Client]:
    metadata = OAuthClientMetadata(
        redirect_uris=[AnyHttpUrl(_REDIRECT)],
        application_type="native",
        grant_types=["authorization_code"],
        token_endpoint_auth_method="none",
        scope=f"openid {READ_SCOPE}",
    )
    storage = _MemoryTokens(OAuthClientInformationFull(client_id=_CLIENT, **metadata.model_dump()))
    callback: AuthorizationCodeResult | None = None

    async def authorize(url: str) -> None:
        nonlocal callback
        assert url.startswith(f"{issuer}/")
        query = parse_qs(urlparse(url).query)
        assert query["code_challenge_method"] == ["S256"]
        assert query["resource"] == [endpoint]
        assert query["scope"] == [READ_SCOPE]
        # Preserve Keycloak's session cookies only for requests to the same loopback realm.
        cookies: dict[str, str] = {}
        async with httpx.AsyncClient(timeout=5.0, trust_env=False) as web:

            async def request(
                method: str, action: str, fields: dict[str, str] | None = None
            ) -> httpx.Response:
                target = urljoin(f"{issuer}/", action)
                assert target.startswith(f"{issuer}/"), "Keycloak form target left the test realm."
                cookie_header = "; ".join(f"{name}={value}" for name, value in cookies.items())
                response = await web.request(
                    method, target, data=fields, headers={"Cookie": cookie_header}
                )
                for header in response.headers.get_list("set-cookie"):
                    name, _, value = header.partition(";")[0].partition("=")
                    if value:
                        cookies[name] = value
                    else:
                        cookies.pop(name, None)
                return response

            form = await request("GET", url)
            redirect = parse_qs(urlparse(form.headers.get("location", "")).query)
            assert form.status_code == 200, (
                f"Keycloak authorization returned HTTP {form.status_code}. "
                f"{redirect.get('error', [])} {redirect.get('error_description', [])}"
            )
            login_form = _FormActions(form.text)
            login = login_form.actions[0]
            consent = await request(
                "POST",
                login,
                {**login_form.hidden, "username": "synthetic-mcp-user", "password": password},
            )
            if consent.is_redirect:
                consent = await request("GET", consent.headers["location"])
            consent_form = _FormActions(consent.text)
            assert _CONSENT in consent_form.text, (
                f"Expected the read permission on the consent page ({consent.status_code}). "
                f"{consent_form.text[-3:]} Cookie names: {sorted(cookies)}"
            )
            [action] = consent_form.actions
            approved = await request("POST", action, {**consent_form.hidden, "accept": "Yes"})
        callback_url = approved.headers["location"]
        assert callback_url.startswith(f"{_REDIRECT}?")
        fields = parse_qs(urlparse(callback_url).query)
        callback = AuthorizationCodeResult(
            code=fields["code"][0], state=fields["state"][0], iss=fields.get("iss", [None])[0]
        )

    async def receive_callback() -> AuthorizationCodeResult:
        assert callback is not None
        return callback

    auth = OAuthClientProvider(
        endpoint,
        metadata,
        storage,
        redirect_handler=authorize,
        callback_handler=receive_callback,
    )
    async with (
        httpx2.AsyncClient(auth=auth, trust_env=False, timeout=10.0) as http,
        Client(streamable_http_client(endpoint, http_client=http)) as client,
    ):
        yield client


async def test_real_oauth_client_can_consent_read_and_lose_access_after_unlinking(
    settings: Settings,
    client: httpx.AsyncClient,
    tmp_path: Path,
) -> None:
    account = await register(client)
    await _record(client, "123.45", occurredOn="2026-10-24")
    subject = str(uuid.uuid4())
    password, secret = token_urlsafe(24), token_urlsafe(24)
    realm = tmp_path / "moneymoney-realm.json"
    realm.write_text(json.dumps(_realm(subject, password, secret)), encoding="utf-8")
    links = tmp_path / "links.json"

    async with _keycloak(realm) as issuer, httpx.AsyncClient(timeout=5.0, trust_env=False) as http:
        links.write_text(
            json.dumps({"issuer": issuer, "subjects": {subject: account["user"]["id"]}})
        )
        async with (
            serve_mcp(
                lambda endpoint: create_pilot_app(
                    settings,
                    McpPilotSettings(
                        issuer_url=AnyHttpUrl(issuer),
                        introspection_url=AnyHttpUrl(
                            f"{issuer}/protocol/openid-connect/token/introspect"
                        ),
                        resource_url=AnyHttpUrl(endpoint),
                        audience=_AUDIENCE,
                        client_id=_AUDIENCE,
                        client_secret=SecretStr(secret),
                        account_links_file=links,
                    ),
                    http,
                )
            ) as endpoint,
            _authorized_client(endpoint, issuer, password) as mcp,
        ):
            [tool] = (await mcp.list_tools()).tools
            assert tool.name == "spending_summary"
            result = await mcp.call_tool(tool.name, {"period": "month", "month": "2026-10"})
            assert result.structured_content
            assert result.structured_content["currencies"][0]["expense"]["amountMinor"] == 12_345

            links.write_text(json.dumps({"issuer": issuer, "subjects": {}}))
            with pytest.raises(MCPError, match="Connect a MoneyMoney account"):
                await mcp.call_tool(tool.name, {})
