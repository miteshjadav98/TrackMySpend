# Development guide

[MoneyMoney overview](../README.md) · [Architecture](architecture.md) · [Configuration](#configuration) · [Tests](#tests)

## Quick start

**Prerequisites:** Docker, [uv](https://docs.astral.sh/uv/) 0.12+, Node.js 24. For Gemini
(optional, otherwise a built-in rules engine is used), also the gcloud CLI.

```bash
cp .env.example .env              # defaults work as-is with the offline rules engine
docker compose up -d              # Postgres 17 + Redis 7.4 (also creates moneymoney_test)
uv sync --all-packages --frozen            # Python 3.12 environment for API + core + dev tools
npm ci                            # web app + generated API types
npm run db:migrate                # Alembic migrations + LangGraph checkpoint tables
npm run dev:api                   # http://localhost:8000  (auto-reload)
npm run dev:web                   # http://localhost:3000  (in a second terminal)
```

Open <http://localhost:3000>, create an account, and start typing.

### Everything in containers

```bash
docker compose --profile app up -d --build
```

This builds both images, runs the migration as a one-shot job, then starts the API and the
web app on the same ports. Stop with `docker compose --profile app down` (add `-v` to wipe
the database).

### Using Gemini

```bash
gcloud auth application-default login
```

Then in `.env`, set `LLM_PROVIDER=gemini` and `GCP_PROJECT=<your project>` (Vertex AI API
enabled). For the containers, also set `GCLOUD_CONFIG_DIR` (see `.env.example`), which
mounts your credentials read-only. If Gemini is slow or down, the turn falls back to the
rules engine instead of failing, and the message metadata records `degraded: true`.

### Using MCP locally

The optional `finance-mcp` command exposes `spending_summary` to a local MCP client over
OAuth. See the [Phase 7 OAuth pilot](../.scratch/phase-7/issues/02-oauth-pilot.md) for issuer and
account-link settings and the local Keycloak verification command.

### Windows notes

- Set `PYTHONUTF8=1` (the test output and some logs contain ₹).
- The API uses a selector event loop on Windows, which psycopg's async driver requires.
  `npm run dev:api` handles this for you.

---

## Repository layout

| Path | What lives there |
| --- | --- |
| `backend/src/finance_core/` | Domain services (auth, users, accounts, categories, merchants, friends, transactions, reports, conversations, audit), database, Redis helpers, LLM layer, LangGraph workflow, agent runtime |
| `backend/migrations/` | Alembic migrations (the only place schema changes happen) |
| `apps/api/src/finance_api/` | FastAPI app: routes, dependencies, security, error envelope, middleware |
| `apps/mcp-server/` | Local read-only spending summary pilot with OAuth |
| `apps/web/` | Next.js app: chat, transactions, friends, settings |
| `packages/contracts/` | `openapi.json` exported from the API and the TypeScript types generated from it |
| `tests/` | `unit/`, `integration/` (real Postgres + Redis), `evals/` (LLM understanding cases) |
| `infrastructure/local/` | Docker Compose init scripts |
| `docs/` | Architecture, progress log, phase reports |
| `.scratch/` | Feature specs and tickets (the local issue tracker) |
| `CLAUDE.md`, `GLOSSARY.md` | Coding standards for contributors and agents; the domain vocabulary |

## Commands

| Command | Does |
| --- | --- |
| `npm run dev:api` / `npm run dev:web` | Run the API / web app with reload |
| `npm run db:migrate` | Apply migrations (also creates the checkpoint tables) |
| `npm run test:api` | All Python tests (integration tests need `docker compose up -d`) |
| `npm run check:api` | ruff lint + format check, mypy `--strict`, import-linter architecture rules |
| `npm run check:web` | TypeScript typecheck + ESLint |
| `npm run build:web` | Production build of the web app |
| `npm run contracts` | Re-export OpenAPI and regenerate the TypeScript types |
| `uv run python -m finance_core.manage prune-checkpoints` | Workflow checkpoint retention (run daily) |

CI (`.github/workflows/ci.yml`) runs lint, type checks, API and browser tests, `alembic check`, contract-drift
checks, and both image builds.

## Configuration

Settings come from environment variables (or `.env` locally). The full list, with
defaults and comments, is in
[`backend/src/finance_core/config.py`](../backend/src/finance_core/config.py). These are the
ones you are most likely to touch:

| Variable | Default | Notes |
| --- | --- | --- |
| `ENVIRONMENT` | `local` | `local`, `test`, `staging`, `production` |
| `DATABASE_URL` | local compose Postgres | `postgresql://…`; the driver prefix is added for you |
| `REDIS_URL` | local compose Redis | Cache, rate limits and locks. Ledger reads continue from Postgres during an outage. Voice pauses until quota checks recover |
| `ALLOWED_ORIGINS` | `http://localhost:3000` | Comma-separated. Used for CORS and the cookie-write origin check |
| `WEB_BASE_URL` | `http://localhost:3000` | Where the web app is served; password reset links point here |
| `RATE_LIMIT_PASSWORD_RESET_PER_EMAIL_PER_HOUR` | `5` | Reset emails per address per hour (counted even when no account exists, so the limit reveals nothing) |
| `RATE_LIMIT_PASSWORD_RESET_PER_IP_PER_HOUR` | `20` | Reset requests per client IP per hour |
| `COOKIE_SECURE` | `true` | Set `false` only for plain-http local dev |
| `LLM_PROVIDER` | `rules` | `rules` (offline) or `gemini` |
| `GCP_PROJECT`, `VERTEX_LOCATION` | –, `global` | Google Cloud project for Vertex AI and voice. Vertex location applies to the chat model |
| `LLM_UNDERSTAND_MODEL`, `LLM_UNDERSTAND_THINKING` | `gemini-3.5-flash-lite`, `low` | Chosen from the eval set; see the config comments |
| `LLM_FALLBACK_TO_RULES` | `true` | Degrade to the rules engine instead of failing a turn |
| `VOICE_ENABLED` | `false` | Show push-to-talk in chat and accept authenticated recordings |
| `VOICE_OUTPUT_ENABLED` | `false` | Offer on-demand and opt-in playback when `VOICE_ENABLED` is also enabled |
| `VOICE_LOCATION`, `VOICE_MODEL` | `eu`, `chirp_3` | Google Speech-to-Text V2 with Chirp 3 in `eu` or `us` |
| `VOICE_TIMEOUT_SECONDS` | `15` | Speech provider deadline |
| `RATE_LIMIT_VOICE_PER_USER_PER_MINUTE`, `RATE_LIMIT_VOICE_PER_USER_PER_DAY` | `4`, `30` | Requests per signed-in user, tracked independently for transcription and synthesis |
| `RATE_LIMIT_VOICE_PER_IP_PER_MINUTE`, `RATE_LIMIT_VOICE_PER_IP_PER_DAY` | `20`, `300` | Requests per client IP, tracked independently for transcription and synthesis |
| `LOG_JSON` | `true` | JSON logs for Cloud Logging; `false` gives readable local logs |
| `FORWARDED_ALLOW_IPS` | `127.0.0.1` | Proxies trusted for `X-Forwarded-For` (used by rate limits) |
| `DATABASE_PREPARED_STATEMENTS` | `false` | Keep `false` behind a transaction-mode pooler |

Rate limits, timeouts, pool sizes and agent limits are also settings, so they can be tuned
per environment without code changes.

### Push-to-talk transcription

Voice is off by default. For local testing, set `VOICE_ENABLED=true` on the API and use HTTPS
or localhost. Set `GCP_PROJECT` to a project with Speech-to-Text enabled and give the API's
Application Default Credentials the Speech Client role. The API image includes FFmpeg. Native
API runs need FFmpeg on `PATH`. Production enablement awaits the full consented accuracy
evaluation. [Voice evaluation instructions](../tests/evals/voice.md).

The browser shows live frequency bars while recording. A clip can be up to 45 seconds or
8 MB, whichever comes first. MoneyMoney handles the clip in memory, sends it to Google
for recognition and discards its server-side audio and unsent transcript after the
request. A retryable failure keeps the clip temporarily in the current browser tab so you
can retry, re-record or cancel. A transcript becomes part of chat history only when you
press **Send**. Typed chat remains available when recording or transcription is unavailable.

For spoken replies, also set `VOICE_OUTPUT_ENABLED=true` and enable Cloud Text-to-Speech
in `GCP_PROJECT`. Clicking **Read aloud** or enabling **Speak replies** sends the selected
saved reply text to Google for synthesis. The API returns temporary MP3 audio. The browser
stops playback when recording starts or the conversation leaves view.

### Finding a password reset link locally

No email provider is configured yet. The only email sender is a console sender: outside
`ENVIRONMENT=production` it writes the whole email, link included, to the API log, and in
production it sends nothing and logs a warning without the link.

1. On the login page, choose **Forgot password?** and submit the email of an existing account.
   The page says the same thing whether or not the account exists.
2. Read the API log: the terminal running `npm run dev:api`, or `docker compose logs api` for
   the containers. Look for "email printed here instead of sent", then the line
   `http://localhost:3000/reset-password#token=…` (it uses `WEB_BASE_URL`). `.env.example` sets
   `LOG_JSON=false`, which keeps the log readable.
3. Open the link within 30 minutes. It works once; using it signs out every device.

## API endpoints added in Phase 2

All are under `/api/v1` and described in the OpenAPI document. Everything except the two
`password-reset` routes needs a signed-in user, and another user's id is a 404.

| Endpoint | Does |
| --- | --- |
| `GET /merchant-rules` | List what MoneyMoney learned (filters `type`, `q`; most recently used first) |
| `PATCH /merchant-rules/{id}` | Change a rule's category |
| `DELETE /merchant-rules/{id}` | Forget a rule |
| `GET /accounts` | List accounts (`includeArchived`, default false) |
| `POST /accounts` | Add an account (name, kind, currency; 409 if the active name exists) |
| `PATCH /accounts/{id}` | Rename, change kind, archive or unarchive |
| `GET /transactions?accountId=` | Filter by account (either end of a transfer) |
| `POST /transactions`, `PATCH /transactions/{id}` | Now accept `accountId`, and for `type: "transfer"` also `toAccountId` |
| `GET /auth/sessions` | List signed-in devices |
| `DELETE /auth/sessions/{id}` | Sign one device out |
| `POST /auth/sessions/revoke-others` | Sign out every other device |
| `POST /auth/password` | Change password (needs the current one; signs out other devices) |
| `POST /auth/password-reset` | Ask for a reset link (always 202) |
| `POST /auth/password-reset/confirm` | Choose a new password with the link's token (204; 422 `reset_link_invalid`) |

## API endpoints added in Phase 3

All are under `/api/v1`, need a signed-in user, and another user's id is a 404.

| Endpoint | Does |
| --- | --- |
| `GET /friends` | List friends with their balances per currency (zero balances left out) |
| `POST /friends` | Add a friend (name, optional email); an email that belongs to a user sends an invite |
| `GET /friends/{id}` | One friend with balances and every shared expense and settlement between you |
| `PATCH /friends/{id}` | Rename or change the email (409 `friend_linked` for a linked friend's email) |
| `DELETE /friends/{id}` | Remove a friend; one with shared history is archived instead |
| `GET /friend-invites` | Invites waiting for your answer |
| `POST /friend-invites/{id}/accept` | Accept: you and the sender are now linked friends |
| `POST /friend-invites/{id}/decline` | Decline (204) |
| `GET /shared-expenses` | List shared expenses you can see (as recorder or participant) |
| `POST /shared-expenses` | Record one: total, currency, date, payer, split `equal` or `exact` and the friends |
| `GET /shared-expenses/{id}` | The total, payer and every share |
| `PUT /shared-expenses/{id}` | Replace the bill and split (recorder only) |
| `DELETE /shared-expenses/{id}` | Delete it for everyone; it cannot be restored |
| `GET /settlements` | List settlements (`friendId` filter) |
| `POST /settlements` | Record a settlement; larger than the balance saves with `exceedsBalance: true` and a warning |
| `DELETE /settlements/{id}` | Delete a settlement |
| `GET /notices` | The "Shared with you" notices |
| `POST /notices/read` | Mark notices as read |
| `GET /transactions` | The list now carries `sharedExpenseId` on a share. A share's amount, date and type change only through the shared expense (409 `shared_expense_locked`) |

### Trying sharing locally with two users

1. Start the app (see [Quick start](#quick-start)) and register two users, for example
   `riya@example.com` and `jaymin@example.com`, in two different browsers (or one normal and
   one private window), because a session is per browser.
2. As Riya, open **Friends** and add "Jaymin" with the email `jaymin@example.com`.
3. As Jaymin, open **Friends**, find Riya's invite and press Accept. They are now linked.
4. As Riya, in chat: "me and Jaymin spent 1000 on pizza, split it". Save it. Riya's
   transactions show a share of 500, and Friends shows "Jaymin owes you 500".
5. As Jaymin, open the app: the "Shared with you" card shows the pizza, and his transactions
   hold his own 500 share.
6. As Riya: "Jaymin paid me 500". The balance goes to zero and Jaymin gets a notice. Neither
   side's income changes.

To try it with one user, add a friend with no email: it works the same, without the invite and
without the friend's side.

## API endpoints added in Phase 4

These routes are under `/api/v1` and scoped to the signed-in user. An import id owned by
someone else returns 404.

| Endpoint | Does |
| --- | --- |
| `POST /imports` | Upload multipart `accountId` and `file` and build a preview |
| `GET /imports` | List previews and past imports |
| `GET /imports/{id}` | Read layout, counts and paginated preview rows (`status`, `offset`, `limit`) |
| `PUT /imports/{id}/layout` | Confirm or correct the columns and date order and remember them for this account |
| `PUT /imports/{id}/sheet` | Switch worksheets using multipart `sheetName` and the original workbook as `file` |
| `PATCH /imports/{id}/rows` | Change row selections, categories and the other account of a transfer |
| `POST /imports/{id}/confirm` | Save selected preview rows |
| `POST /imports/{id}/undo` | Soft-delete transactions created by the import and release their row fingerprints |
| `DELETE /imports/{id}` | Discard an unconfirmed preview |

Pass the returned `previewRevision` as a query parameter to layout, worksheet, row-edit and
confirm requests. Multi-worksheet previews require it. If the server reports `stale_preview`
(409), reload the preview and review the latest rows before trying again.

### Trying a statement import locally

1. Follow [Quick start](#quick-start), sign in and add an INR bank account under **Settings**.
2. Open **Transactions → Import statement**, select the account and upload
   [the Axis CSV](../tests/fixtures/statements/axis_savings.csv) or
   [the ICICI workbook](../tests/fixtures/statements/icici_savings.xlsx). Both hold synthetic data.
3. Check the date and amount columns. With the workbook, use the **Worksheet** menu to try
   the other table. Review the rows, edit a category or change which rows to include, then
   select **Import**. Rows marked **Likely duplicate** begin unticked. The description and
   source of the existing transaction help you decide whether to tick a row back on.
4. Check the transactions for that account. Upload the same statement again to see the
   saved rows marked as skipped. From **Imports**, select the original import to undo it.

To see a payment across two statements, add an INR bank account named **HDFC Savings** and an
INR credit card named **HDFC Rewards Card**. Import the synthetic
[savings statement](../tests/fixtures/statements/hdfc_card_payment.csv), accepting the card
payment as a transfer, then import the
[card statement](../tests/fixtures/statements/hdfc_rewards_card.csv). The matching row joins the
existing transfer. These steps work in either order.

## Database migrations

- Apply: `npm run db:migrate`. In deployed environments this runs as a separate job
  before the new API version takes traffic. The API never runs DDL itself.
- Create: change the SQLAlchemy models, then
  `cd backend && uv run alembic revision --autogenerate -m "describe the change"`. Review
  the generated file, because autogenerate misses some things (check constraints, data
  migrations).
- Verify: `cd backend && uv run alembic check` must report no drift. CI enforces this.
- Workflow checkpoint tables (`agent` schema) are managed by LangGraph's own setup, which
  `migrate` also runs.

## API contracts

The API's OpenAPI document is the contract between backend and frontend. After changing a
request or response model:

```bash
npm run contracts   # writes packages/contracts/openapi.json and src/schema.d.ts
```

Commit both files. CI fails if either one is stale. The web app imports types from
`@moneymoney/contracts` and calls the API through `openapi-fetch`, so a breaking backend
change shows up as a TypeScript error.

## Tests

```bash
docker compose up -d
npm run test:api
```

For the historical voice checks, see the
[Phase 6 verification report](../docs/phase-6-report.md).

- **Unit:** money, dates and periods, reconciliation, workflow logic, category precedence,
  merchant keys, device labels, transfer and "paid from" phrasing, the console email sender,
  error mapping. These need no services.
- **Integration:** run against a separate `moneymoney_test` database and Redis db 1. They
  cover auth, sessions and password changes, user isolation, idempotency, optimistic locking,
  cache invalidation, merchant rules, accounts, transfers, password reset, friends and invites, shared expenses, balances and settlements, notices, a Redis outage, clarify/resume, a restart
  mid-question, double-texting, a Gemini outage, crash recovery and SSE. Locally they skip if
  the services are down; in CI they fail. Point `TEST_DATABASE_URL` / `TEST_REDIS_URL`
  elsewhere to run two suites side by side.
- **LLM eval (opt-in, calls Gemini):**
  `RUN_LIVE_LLM=1 uv run pytest tests/unit/test_understanding_eval.py -s`. Use repeated
  runs when comparing models, because a single run is noisy.
- **Voice eval (opt-in, calls Google Speech and Gemini):** See
  [the voice fixture and scoring instructions](../tests/evals/voice.md). Automated API and
  browser tests use local encodings and fake provider responses.
