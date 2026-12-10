"""Validate OAuth access tokens through a configured issuer's introspection endpoint."""

from __future__ import annotations

from typing import Literal

import httpx
from mcp.server.auth.provider import AccessToken, TokenVerifier
from pydantic import BaseModel, StrictBool, StrictInt, ValidationError


class _TokenStatus(BaseModel):
    active: StrictBool
    iss: str | None = None
    aud: str | list[str] | None = None
    sub: str | None = None
    client_id: str | None = None
    exp: StrictInt | None = None
    scope: str = ""
    token_type: str | None = None
    typ: Literal["Bearer"] | None = None


class IntrospectionVerifier(TokenVerifier):
    """Accept active bearer access tokens issued for one resource audience."""

    def __init__(
        self,
        http: httpx.AsyncClient,
        *,
        issuer: str,
        endpoint: str,
        resource: str,
        audience: str,
        client_id: str,
        client_secret: str,
    ) -> None:
        self._http = http
        self._issuer = issuer
        self._endpoint = endpoint
        self._resource = resource
        self._audience = audience
        self._auth = httpx.BasicAuth(client_id, client_secret)

    async def verify_token(self, token: str) -> AccessToken | None:
        try:
            response = await self._http.post(
                self._endpoint,
                data={"token": token, "token_type_hint": "access_token"},
                auth=self._auth,
                follow_redirects=False,
            )
            response.raise_for_status()
            contents = _TokenStatus.model_validate_json(response.content)
        except (httpx.HTTPError, ValidationError):
            return None

        audiences = [contents.aud] if isinstance(contents.aud, str) else contents.aud or []
        if (
            not contents.active
            or contents.iss != self._issuer
            or self._audience not in audiences
            or not contents.sub
            or not contents.client_id
            or contents.exp is None
            or (contents.token_type or "").casefold() != "bearer"
        ):
            return None
        return AccessToken(
            token=token,
            subject=contents.sub,
            client_id=contents.client_id,
            scopes=contents.scope.split(),
            expires_at=contents.exp,
            resource=self._resource,
        )
