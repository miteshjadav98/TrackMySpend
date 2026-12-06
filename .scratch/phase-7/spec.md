# Phase 7 draft — MoneyMoney MCP server

## First milestone

Let a signed-in MoneyMoney user retrieve their spending summary from a supported MCP client.
Start with a read-only tool backed by `finance_core.reports.ReportService`. Resolve the user and
reporting period on the server using the same user context and date rules as the web API. Return
exact amounts by currency, with the period and currency visible in the response.

Ticket 01 covers the first end-to-end slice using synthetic accounts and test credentials.
Choose the first supported client and production authorization server before external rollout.

## Sizing and architecture

Size the first milestone for a pilot of tens of users and up to five peak requests per second.
The tool reads the current Postgres ledger and reuses the report cache. Each call returns one
bounded summary, so the pilot adds no ledger storage. Keep the MCP adapter alongside the API
in the Python workspace and reuse the existing domain service. The adapter needs its own HTTP
authorization boundary because the web app's session cookie only authenticates the web API.

```mermaid
flowchart LR
    Client[MCP client] --> MCP[MoneyMoney MCP adapter]
    Client --> Auth[Authorization server]
    MCP --> Verify[Token verification and account lookup]
    Verify --> Reports[ReportService]
    Reports --> Ledger[(Postgres ledger)]
    Reports --> Cache[(Redis report cache)]
```

## Authorization and read contract

- Use the official Python MCP SDK over Streamable HTTP. Choose a protocol revision supported
  by the first target client and verify discovery and tool calls against it.
- Protect the endpoint with OAuth 2.1. Publish protected-resource metadata and validate the
  token's issuer, intended resource, expiration, and read scope on each request. Resolve the
  issuer and subject to a MoneyMoney user through a verified account link. Tool arguments carry
  report filters. User identity comes from the verified link. [Python MCP SDK authorization](https://py.sdk.modelcontextprotocol.io/run/authorization/)
- Return exact spent, received, and net totals by currency for a supported period. Reuse the
  existing summary bounds, currency handling, and behavior when Redis is unavailable.
- Exercise two linked users and an unlinked identity. Missing, expired, or mis-scoped
  credentials must fail before a report is queried.

## Later milestones

After the read-only slice, verify a real client through OAuth discovery and consent against a
staging environment. Confirm what client permissions the user sees and how an account link is
revoked. Add more read tools only once their response bounds and permissions are defined.

Enable transaction writes in a later milestone after the approval flow is specified and tested.
The user must review the exact transaction in MoneyMoney and approve it before a ledger write.
An approved write uses the existing idempotent domain service and audit transaction. Approval
must be limited to one user, one proposal, and a bounded validity period.

## Failure and rollout

Reject requests when token verification or account lookup cannot establish identity. Reuse the
API's typed service-unavailable behavior for database outages. Track report duration, request
volume, and rate-limit outcomes. Keep tokens, report contents, and account identifiers out of
logs. Watch report p95 and database pool wait before increasing rollout. Keep the route behind
an opt-in deployment setting until the selected client passes the end-to-end checks.
