# 01 — Read-only MCP spending summary

Build the first spending-summary tool using the existing reporting service. Use an isolated test
issuer or token verifier and synthetic ledger data to verify the entire tool call over HTTP.

Spec [Phase 7 draft](../spec.md)

**Status:** done

- [x] A compatible MCP client can discover and call the tool against a local test instance.
- [x] The tool obtains the MoneyMoney identity from verified request context. Tests cover two
  users, a missing or expired token, the wrong audience, missing read scope, and an unlinked
  identity.
- [x] The tool resolves periods with the user's timezone and matches the web API's exact
  totals for one and multiple currencies.
- [x] The local smoke test runs with synthetic financial data. The endpoint is disabled by
  default in normal application deployments.
- [x] The tool exposes only a spending-summary read. No approval flow or transaction write
  is needed to run this first slice.

## Comments

Integrated implementation `31175ab` from `phase-7/t01-spending-summary`. The official
Python MCP client called the tool over loopback HTTP against a dedicated PostgreSQL
database and Redis index. The first ticket uses synthetic tokens and account links.

The full backend suite passed 938 tests with two opt-in Gemini tests skipped. Ruff,
strict mypy, and import boundaries passed. A fresh API-only install with the same
files copied by the Dockerfile loaded successfully with the MCP package absent.
