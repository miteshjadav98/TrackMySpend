# MoneyMoney

[![CI](https://github.com/miteshjadav98/TrackMySpend/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/miteshjadav98/TrackMySpend/actions/workflows/ci.yml)

**Track spending by chat, voice or bank statement.** Ask how much you spent on food last month, open the category and see the transactions behind the answer. MoneyMoney calculates totals from saved entries in PostgreSQL. You can run the core app locally without a cloud account.

[Quick start](#quick-start) · [Try a sample PDF](#trying-a-statement-import-locally) · [Privacy](#privacy) · [Developer guide](docs/development.md) · [Architecture](docs/architecture.md)

## Quick start

With Docker Compose installed, run these commands from a fresh checkout. Keep your existing `.env` if you already have one.

```bash
cp -n .env.example .env
docker compose --profile app up -d --build
```

Open [localhost:3000](http://localhost:3000) and create a local login. The first start builds the web app and API, starts PostgreSQL and Redis, and applies migrations. To stop the stack and keep the database, run `docker compose --profile app down`.

## Trying a statement import locally

1. Under **Settings**, add an INR bank account. For a clean comparison, use a new profile.
2. Download the [fictional February statement](apps/web/tests/fixtures/statements/centered.pdf). Open **Transactions → Import statement**, choose the account and file, then select **Read statement**.
3. Review the suggested categories and select **Import**. You can correct a category or exclude a row before saving.
4. Open **Reports → Monthly reports**. Choose **February 2025** for the breakdown or **View entries** for the underlying transactions. Use **Show all** for older months.

| Date | Example entry | Category | Spent | Received |
| --- | --- | --- | ---: | ---: |
| 11 Feb | Zomato lunch | Food & Dining | ₹320 | |
| 11 Feb | Rapido ride | Transport | ₹80 | |
| 14 Feb | Example Company | Salary | | ₹2,000 |
| **February** | **Net +₹1,600** | | **₹400** | **₹2,000** |

Food accounts for **80%** of this month's spending. Transfers between your accounts stay visible in the transaction list and are excluded from spending totals. Reports keep currencies separate.

```mermaid
flowchart LR
    P["Text PDF"] --> B["Extract in browser"]
    B --> R["Review categories and duplicates"]
    F["CSV or XLSX"] --> R
    R -->|Confirm| L[("Saved entries")]
    L --> M["Monthly reports"]
    M --> C["Category breakdown"]
    M --> T["View entries"]
```

Try the same file again to see duplicate handling. To undo the demo, open **Imports** and select the original import. You can also try the [sample CSV](tests/fixtures/statements/axis_savings.csv) or [sample workbook](tests/fixtures/statements/icici_savings.xlsx).

Files can contain up to 5,000 rows and be up to 5 MB. PDFs need selectable text and a supported table layout, with a maximum of 300 pages. For a scan or an ambiguous table, use a CSV or Excel export.

## Everyday use

| Try this | What to look for |
| --- | --- |
| “Spent ₹150 on dinner yesterday via UPI” | A dated Food & Dining entry |
| “How much did I spend this month?” | A total based on saved transactions |
| “Aaj dinner pe dedh sau rupaye kharch kiya” | A ₹150 dinner in Hinglish |
| “આ મહિને કેટલો ખર્ચ થયો?” | A monthly spending question in Gujarati |

You can also split a bill with friends, settle balances, track card payments and loans, and review suggested categories for earlier imports. Your saved merchant preferences guide future suggestions.

**Voice is optional.** Choose **Auto-detect**, English, Hindi/Hinglish or Gujarati at the top right of chat. Tap the microphone, then **Stop and transcribe**. Review the text before sending. If Gujarati is misheard, choose **Retry in ગુજરાતી** before editing. A retry or automatic second pass can incur another speech charge.

## Privacy

- **Local defaults** use `LLM_PROVIDER=rules`, `VOICE_ENABLED=false` and `VOICE_OUTPUT_ENABLED=false`. The local Docker database persists in a volume.
- **PDF imports** keep the original PDF and password in the browser. Extracted transaction rows go to the configured API for preview and import.
- **Optional cloud features** send chat context and filtered text and direction for unmatched statement rows to Gemini on Vertex AI. Filtering can leave identifying details. Google Speech receives recordings for transcription and selected reply text for speech synthesis when enabled. See [Gemini setup](docs/development.md#using-gemini) and [voice setup](docs/development.md#push-to-talk-transcription).
- **Contributing** requires fictional examples. Keep real statements, recordings, screenshots, logs, backups and credentials outside the checkout. Review staged changes before pushing. Ignore rules cannot protect a tracked file that has been replaced.

## How it works

```mermaid
flowchart TD
    Web["Next.js · React"] --> API["FastAPI"]
    API --> Chat["LangGraph chat"]
    Chat --> Core["Ledger and report services"]
    API --> Core
    Core --> DB[("PostgreSQL")]
    API --> Redis[("Redis · limits and cache")]
    Chat -. Optional .-> AI["Gemini on Vertex AI"]
    API -. Optional .-> Speech["Google Cloud Speech"]
    MCP["Read-only MCP pilot"] --> Core
```

For native development, tests, migrations and API contracts, see the [development guide](docs/development.md). The [architecture notes](docs/architecture.md) explain the ledger and the [OAuth pilot](.scratch/phase-7/issues/02-oauth-pilot.md) covers read-only spending summaries.

## Roadmap

This is a local MVP. Production email delivery and broader consented voice accuracy testing are still pending. See the [build history](docs/PROGRESS.md) and [voice evaluation guide](tests/evals/voice.md).
