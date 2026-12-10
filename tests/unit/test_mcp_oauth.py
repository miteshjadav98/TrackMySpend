"""Check that OAuth introspection only grants access for the configured resource."""

from __future__ import annotations

from urllib.parse import parse_qs

import httpx
import pytest

from finance_mcp.oauth import IntrospectionVerifier

ISSUER = "https://issuer.example.test/realm"
RESOURCE = "https://mcp.example.test/mcp"
ENDPOINT = f"{ISSUER}/introspect"
AUDIENCE = "moneymoney-reports"
CLAIMS = {
    "active": True,
    "iss": ISSUER,
    "aud": [AUDIENCE, "secondary-audience"],
    "sub": "verified-subject",
    "client_id": "mcp-client",
    "exp": 2_000_000_000,
    "scope": "openid reports:read",
    "token_type": "Bearer",
    "typ": "Bearer",
}


def _verifier(client: httpx.AsyncClient) -> IntrospectionVerifier:
    return IntrospectionVerifier(
        client,
        issuer=ISSUER,
        endpoint=ENDPOINT,
        resource=RESOURCE,
        audience=AUDIENCE,
        client_id="resource-client",
        client_secret="synthetic-secret",
    )


async def test_introspection_binds_verified_identity_and_scope_to_the_resource() -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == ENDPOINT
        assert request.headers["authorization"].startswith("Basic ")
        assert parse_qs(request.content.decode()) == {
            "token": ["synthetic-token"],
            "token_type_hint": ["access_token"],
        }
        return httpx.Response(200, json=CLAIMS)

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        result = await _verifier(client).verify_token("synthetic-token")
    assert result is not None
    assert result.subject == "verified-subject"
    assert result.client_id == "mcp-client"
    assert result.scopes == ["openid", "reports:read"]
    assert result.resource == RESOURCE


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("active", False),
        ("active", "true"),
        ("iss", "https://other.example.test"),
        ("aud", ["another-resource"]),
        ("sub", None),
        ("client_id", None),
        ("exp", None),
        ("exp", True),
        ("typ", "Refresh"),
        ("token_type", "DPoP"),
    ],
)
async def test_introspection_rejects_inactive_tokens_or_invalid_claims(
    key: str, value: object
) -> None:
    def respond(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={**CLAIMS, key: value})

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        assert await _verifier(client).verify_token("synthetic-token") is None


async def test_introspection_never_follows_a_redirect_with_client_credentials() -> None:
    requests: list[str] = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(str(request.url))
        return httpx.Response(307, headers={"location": "https://other.example.test"})

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(respond), follow_redirects=True
    ) as client:
        assert await _verifier(client).verify_token("synthetic-token") is None
    assert requests == [ENDPOINT]
