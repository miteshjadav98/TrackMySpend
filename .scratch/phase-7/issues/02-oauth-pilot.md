# 02 — OAuth pilot for the read-only MCP client

Verify that the official Python MCP client can discover the authorization server, sign in,
request `reports:read`, and call `spending_summary` with an issuer-verified access token.
Use a disposable Keycloak realm and synthetic MoneyMoney ledger for local verification.

**Status:** done

- [x] Verify the authorization code flow with PKCE and the read consent screen locally.
- [x] Check issuer, audience, access token type, expiry, and scope before allowing a tool request.
- [x] Remove a pilot account link and verify that the next tool call with the same token fails.
- [x] Connect the official Python MCP client through OAuth on loopback and verify the exact
  spending summary against the synthetic ledger.

## Running the local verification

Use an isolated test Postgres database and Redis index. The test setup resets their schemas and
cache. Start the local stores and install the workspace packages as described in the README.
The test launches a disposable Keycloak container on loopback and stops it on exit.

```bash
RUN_LIVE_MCP_OAUTH=1 uv run pytest -q tests/integration/test_mcp_oauth.py
```

## Starting the standalone pilot

Run `uv run --package finance-mcp finance-mcp` with the local `DATABASE_URL` and `REDIS_URL`
and the environment variables below. The standalone process binds to `127.0.0.1`, on port
8100 by default.

| Environment variable | Value |
| --- | --- |
| `MCP_ISSUER_URL` | Exact issuer URL from the identity provider's metadata |
| `MCP_INTROSPECTION_URL` | Token introspection endpoint on the issuer's origin |
| `MCP_RESOURCE_URL` | Loopback URL the client connects to, such as `http://127.0.0.1:8100/mcp` |
| `MCP_AUDIENCE` | Audience dedicated to this reports resource in the identity provider |
| `MCP_CLIENT_ID`, `MCP_CLIENT_SECRET` | Resource-server credentials for introspection |
| `MCP_ACCOUNT_LINKS_FILE` | Private local JSON file containing the issuer and verified subject-to-user mappings |
| `MCP_PORT` | Optional local port override |

The account-links file uses `{"issuer": "<exact issuer URL>", "subjects": {"<verified subject>": "<MoneyMoney user UUID>"}}`.
Use an empty `subjects` object to start without connected accounts. Provision mappings only for
verified identities in that issuer. Replace the file atomically when changing or removing a link.
The next tool call reads the updated mapping, including when the client still holds a valid token.

## Comments

Reverified on 10 December 2026. All 15 focused MCP tests passed. The official Python MCP client
completed discovery, Keycloak sign-in and consent, and PKCE code exchange on localhost. It received
the synthetic ₹123.45 summary. Removing the account link blocked the next tool call while the
access token was still valid. The installed `finance-mcp` command published resource metadata and
returned an OAuth challenge for an unauthenticated request.

The full backend suite passed 947 tests with the live OAuth test enabled. Four FFmpeg tests and
two opt-in Gemini tests were skipped. Ruff, strict mypy, and import boundaries passed.
