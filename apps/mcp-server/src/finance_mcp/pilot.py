"""Run the local MCP pilot with a configured OAuth issuer and explicit account links."""

from __future__ import annotations

import asyncio
import uuid
from pathlib import Path
from typing import Self

import httpx
import uvicorn
from pydantic import AnyHttpUrl, BaseModel, Field, SecretStr, ValidationError, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from starlette.applications import Starlette

from finance_core.config import Settings
from finance_mcp.oauth import IntrospectionVerifier
from finance_mcp.server import create_mcp_app

_LOOPBACK = {"localhost", "127.0.0.1", "[::1]"}
_LINKS_FILE_LIMIT = 65_536


class McpPilotSettings(BaseSettings):
    """Configuration required to start the standalone read-only pilot."""

    model_config = SettingsConfigDict(env_prefix="MCP_", hide_input_in_errors=True)

    issuer_url: AnyHttpUrl
    introspection_url: AnyHttpUrl
    resource_url: AnyHttpUrl
    audience: str = Field(min_length=1)
    client_id: str = Field(min_length=1)
    client_secret: SecretStr = Field(min_length=1)
    account_links_file: Path
    port: int = Field(default=8100, ge=1, le=65_535)

    @model_validator(mode="after")
    def verify_urls(self) -> Self:
        for url in (self.issuer_url, self.introspection_url, self.resource_url):
            if url.username is not None or url.query is not None or url.fragment is not None:
                raise ValueError("MCP URLs must omit credentials, query strings, and fragments.")
            if url.scheme != "https" and url.host not in _LOOPBACK:
                raise ValueError("MCP URLs must use HTTPS outside localhost.")
        if self.introspection_url.host != self.issuer_url.host or (
            self.introspection_url.scheme,
            self.introspection_url.port,
        ) != (self.issuer_url.scheme, self.issuer_url.port):
            raise ValueError("The issuer and introspection endpoint must share an origin.")
        return self


class _AccountLinks(BaseModel):
    issuer: str
    subjects: dict[str, uuid.UUID]


def _read_links(path: Path, issuer: str) -> _AccountLinks:
    with path.open("rb") as file:
        data = file.read(_LINKS_FILE_LIMIT + 1)
    if len(data) > _LINKS_FILE_LIMIT:
        raise ValueError("The MCP account links file is too large.")
    links = _AccountLinks.model_validate_json(data)
    if links.issuer != issuer:
        raise ValueError("The MCP account links file belongs to a different issuer.")
    return links


def create_pilot_app(
    settings: Settings, config: McpPilotSettings, http: httpx.AsyncClient
) -> Starlette:
    """Use only operator-provisioned mappings from verified OAuth subjects to user IDs."""
    issuer = str(config.issuer_url)
    _read_links(config.account_links_file, issuer)

    async def lookup(subject: str) -> uuid.UUID | None:
        try:
            links = await asyncio.to_thread(_read_links, config.account_links_file, issuer)
        except (OSError, ValueError):
            return None
        return links.subjects.get(subject)

    return create_mcp_app(
        settings,
        issuer_url=config.issuer_url,
        resource_url=config.resource_url,
        token_verifier=IntrospectionVerifier(
            http,
            issuer=issuer,
            endpoint=str(config.introspection_url),
            resource=str(config.resource_url),
            audience=config.audience,
            client_id=config.client_id,
            client_secret=config.client_secret.get_secret_value(),
        ),
        resolve_account=lookup,
    )


async def _serve(settings: Settings, config: McpPilotSettings) -> None:
    async with httpx.AsyncClient(timeout=5.0, trust_env=False) as http:
        app = create_pilot_app(settings, config, http)
        server = uvicorn.Server(
            uvicorn.Config(app, host="127.0.0.1", port=config.port, access_log=False, ws="none")
        )
        await server.serve()


def main() -> None:
    """Start the pilot only when explicitly invoked with issuer and account-link settings."""
    try:
        config = McpPilotSettings()
    except ValidationError:
        raise SystemExit(
            "Configure MCP issuer, audience, client credentials, resource URL, and account links."
        ) from None
    try:
        asyncio.run(_serve(Settings(), config))
    except (OSError, ValueError):
        raise SystemExit(
            "MCP startup failed. Check the resource URL and the issuer-scoped links file."
        ) from None
