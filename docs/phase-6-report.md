# Phase 6 verification

Verified locally on 1 December 2026. Tickets 01–07 are merged into the local
`phase-6/integration` branch. Ticket 08 consolidates documentation, measurements,
and review. Owner acceptance, hosted CI, and the consented voice accuracy gate are
pending.

## Delivered behavior

Account balances derive from dated balance anchors and ledger cash effects. An
account without an anchor has an unknown balance. Assets and liabilities have
explicit held/owed semantics, including overdrafts and credits. Position totals
remain separated by currency and identify excluded unknown accounts.

Credit-card bills track statement periods, total/minimum due, payment allocation,
and overdue state. Confirmed card payments are ordinary transfers with oldest-issued
unpaid bill allocation. Corrections, transfer edits, deletion, restoration, and
excess payments preserve ledger and allocation consistency. Loan accounts support
lender, installment, and next-due metadata through debt plans. Interest and future
transactions are never inferred.

The existing chat workflow supports balances, position, bills, debt plans,
borrowing, repayment, and upcoming obligations. Writes use owned account choices,
explicit review, audited domain services, and existing turn replay. Exact values
come from the server. English, Hinglish, and Gujarati replies use owned copy.

Push-to-talk records up to 45 seconds and 8 MB. An inline microphone beside Send
shows frequency bars from the same microphone stream. Stopping produces an
editable transcript that the user explicitly sends through the ordinary text path.
Cancel, retry, permission failure, and transcription failure preserve typed drafts.

## Verification evidence

The final Ticket 08 backend suite passed 936 tests, including both review regressions. Two opt-in live unit tests were
skipped. The separately executed live evaluation below supplies provider evidence.
All 45 Chrome browser tests passed against the production build, including real
Web Audio frequency response, microphone release, keyboard, and narrow layout checks.
Ruff, formatting, strict mypy, import boundaries, web lint/typecheck, OpenAPI and
TypeScript generation drift, and migration drift passed. API and web Docker images
built locally as `moneymoney-api:t07-local` and `moneymoney-web:t07-local`.

Reproduce the checks with a dedicated disposable test database and Redis index.
The test suite drops and migrates that database and flushes that Redis database.

```bash
TEST_DATABASE_URL=postgresql://moneymoney:moneymoney@localhost:5432/moneymoney_test_p6t07_root \
TEST_REDIS_URL=redis://localhost:6379/9 CI=1 uv run pytest -q
npm run check:api
npm run check:web
npm run contracts
npm run build -w web -- --webpack
PLAYWRIGHT_CHANNEL=chrome npm run test:browser -w web -- --workers=4
DATABASE_URL=postgresql://moneymoney:moneymoney@localhost:5432/moneymoney_test_p6t07_root \
uv run alembic -c backend/alembic.ini check
docker build -t moneymoney-api:t07-local -f apps/api/Dockerfile .
docker build -t moneymoney-web:t07-local -f apps/web/Dockerfile .
```

FFmpeg must be installed for the audio decoder checks. This machine used FFmpeg
from the existing API image through a temporary stdin/stdout wrapper with container
networking disabled. The preview uses database `moneymoney_phase6_local` and Redis
index 12. Test stores are separate.

Migrations 0018–0023 add account anchors, card bills and lifecycle, payment
allocation overrides, debt plans, and assistant language. Existing accounts retain
unknown balances until anchored. The current migration head is 0023.

## Live understanding evaluation

Vertex Gemini 3.5 Flash-Lite, thinking low, prompt `understand_v6`, concurrency four.
The final production pipeline includes deterministic reconciliation. Five runs of
36 synthetic English, Hinglish, and Gujarati liability cases passed all 180 cases.
Each run passed all 19 exact-money cases and all 21 liability-write cases. No call
used fallback. Provider-only correctness ranged from 27/36 to 29/36.

| Run | Final correct | Provider-only correct | Provider p50 ms | Provider p95 ms |
| --- | --- | --- | --- | --- |
| 1 | 36/36 | 29/36 | 1467 | 4657.75 |
| 2 | 36/36 | 28/36 | 1430.5 | 1846.5 |
| 3 | 36/36 | 28/36 | 1386 | 1939.25 |
| 4 | 36/36 | 27/36 | 1330 | 2061.25 |
| 5 | 36/36 | 27/36 | 1306 | 1619.25 |

Compatibility checks passed 30/30 Indian-language cases and 59/60 English cases,
including all eight report cases. The English miss omitted the period for
“show my transfers this month”. These compatibility runs each had one repeat.
Raw results are retained in the phase's synthetic evaluation artifacts.

```bash
GCP_PROJECT=your-project VERTEX_LOCATION=global uv run python -m tests.evals.run_understanding \
  --liabilities --runs 5 --concurrency 4 --output .scratch/phase-6/liability-understanding-live.json
```

The preview was restarted with `LLM_PROVIDER=gemini`. Startup identifies
`gemini:gemini-3.5-flash-lite`. A direct call through the same client factory read
“Hello, what's my spend during the last month?” as `spending_summary` with
`last_month`, without fallback, in 2203 ms. Earlier owner preview turns used the
local offline parser because the preview had been launched with `LLM_PROVIDER=rules`.

## Speech privacy and accuracy

Google Speech-to-Text V2 uses Chirp 3 in `eu` with explicit `en-IN`, `hi-IN`, and
`gu-IN` recording choices. A synthetic English clip verified live transcription.
Owner preview logs also showed successful transcription requests. Observed provider
latencies on three preview requests were 3380.6, 4566.8, and 5822.2 ms. These are
individual observations with different clip lengths, not a latency percentile study.

Application code processes audio in memory and discards it after processing. The
API returns text for review, while voice logs contain request IDs, language,
bounded byte/duration metadata, outcome, and latency. Automated tests assert audio
and transcript contents are absent from voice log records. Sending reviewed text
stores it as an ordinary conversation turn. The browser closes the microphone and
Web Audio resources on stop, cancel, and component cleanup.

Per-user defaults are four requests per minute and 30 per day. Per-IP defaults
are 20 per minute and 300 per day. Rate-limit checks fail closed when Redis is
unavailable. Audio validation caps duration and size before provider recognition.
Provider calls time out with actionable retry feedback. These limits bound request
volume and clip duration, while cloud billing remains usage based.

The consented fixture set with at least three speakers per language, clean and
moderate-noise recordings, remains unavailable. End-to-end amount, currency,
account, and intent accuracy therefore remains unverified. The runner and fixture
requirements are documented in `tests/evals/voice.md`.

## Release status

Hosted CI and owner acceptance remain pending. The final release also requires
the consented voice accuracy evaluation. Local verification and integration merges
do not constitute a main-branch release.

## Balance performance and allocation races

The reproducible runner `tests.evals.benchmark_accounts` seeds 100,000 synthetic
movements in an uncommitted transaction and rolls them back. Measurements include
service queries, money formatting, and JSON serialization. Redis and HTTP are
bypassed. Each operation has one warmup and 20 timed samples with retained database
and OS buffers. This machine used Docker PostgreSQL 17.12 on Darwin arm64.

| Operation | p50 ms | p95 ms |
| --- | --- | --- |
| Named account balance | 23.90 | 34.91 |
| Accounts overview | 32.15 | 32.90 |
| 50-row history, offset 0 | 120.17 | 124.75 |
| 50-row history, offset 50 | 117.75 | 120.81 |
| 50-row history, offset 50,000 | 137.76 | 140.95 |
| 50-row history, offset 99,950 | 140.65 | 143.15 |

All local p95 values meet the one-second target. These single-user timings do not
establish production capacity. The runner checks exact balance, excluded unknown
accounts, page boundaries, and running balances. Measurements are retained in
`.scratch/phase-6/account-benchmark.json`.

```bash
TEST_DATABASE_URL=postgresql://moneymoney:moneymoney@localhost:5432/moneymoney_bench_phase6 \
uv run python -m tests.evals.benchmark_accounts --output .scratch/phase-6/account-benchmark.json
```

The bill allocation and lifecycle suite passed 16 tests on separate stores.
Competing allocation corrections returned one success and one conflict, with
10,000 plus 2,050 minor units allocated against 12,050 due. Overlapping bill creation
and restore-versus-replacement races passed.

## Review

The senior review compared `main...776d275`, tracing balance ownership, bill
allocation, chat review/replay, voice upload/cleanup, and API configuration. UI,
migrations, documentation, and generated contracts received a lighter pass.
GLOSSARY and ADR 0003 match the anchor and cash-effect implementation.

Two P2 findings were fixed in this verification ticket. Loan-cycle payment
windows lacked an upper bound, allowing a late repayment to appear in several
overdue cycles. The fix uses non-overlapping previous-due-exclusive,
next-due-inclusive windows. Recent repayment history retains later payments.
CORS omitted PUT, blocking allowlisted cross-origin bill, plan, and allocation
writes. PUT is now allowlisted alongside existing methods. Dedicated regressions
cover the four-cycle repayment scenario and allowed/foreign-origin preflight.

The API image was rebuilt successfully after both Ticket 08 fixes as
`moneymoney-api:t08-local`. Web source is unchanged from the successful Ticket 07
web image. Superseded API images and unused build cache were removed after the
build. The preview audio decoder now uses the Ticket 08 image.
