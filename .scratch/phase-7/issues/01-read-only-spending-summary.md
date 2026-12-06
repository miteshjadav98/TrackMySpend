# 01 — Read-only MCP spending summary

Build the first spending-summary tool using the existing reporting service. Use an isolated test
issuer or token verifier and synthetic ledger data to verify the entire tool call over HTTP.

Spec [Phase 7 draft](../spec.md)

**Status:** ready-for-agent

- [ ] A compatible MCP client can discover and call the tool against a local test instance.
- [ ] The tool obtains the MoneyMoney identity from verified request context. Tests cover two
  users, a missing or expired token, the wrong audience, missing read scope, and an unlinked
  identity.
- [ ] The tool resolves periods with the user's timezone and matches the web API's exact
  totals for one and multiple currencies.
- [ ] The local smoke test runs with synthetic financial data. The endpoint is disabled by
  default in normal application deployments.
- [ ] The tool exposes only a spending-summary read. No approval flow or transaction write
  is needed to run this first slice.
