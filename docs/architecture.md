# Architecture

How MoneyMoney is put together, why it is shaped this way, and what has to be true to run
it in production. For setup and commands, see the [README](../README.md).

## Shape and sizing

MoneyMoney is a **modular monolith**. There is one Python core library, one API service, and
one web app, backed by one Postgres database and one Redis instance.

This matches the expected load. A personal finance app with up to around 100K users sees
tens of requests per second at peak. Most of those are small writes and reads scoped to one
user, and the expensive part is the LLM call, not the database. One well-indexed Postgres
handles that comfortably, so microservices would add network hops, retries and deploys
without solving a problem we have.

Financial correctness pushes the bar up, though. Even at low traffic, money must be exact,
saves must be idempotent, every change needs an audit trail, and one user must never see
another user's data. Those requirements shape most of the decisions below.

The seams for growth are already in place. Domain services know nothing about HTTP or the
LLM, so an MCP server (Phase 7) or a background worker can reuse them unchanged.

## Components

```mermaid
flowchart LR
    browser["Browser"] -->|"HTTPS, same origin"| web["Next.js web app<br/>apps/web"]
    web -->|"/api/* rewrite<br/>(load balancer path rule in prod)"| api["FastAPI<br/>apps/api"]
    api --> core["finance-core<br/>domain services + agent"]
    core --> pg[("PostgreSQL<br/>identity · ledger · chat · audit · agent")]
    core --> redis[("Redis<br/>cache · rate limits · locks")]
    core --> gemini["Gemini on Vertex AI"]
    core -->|"Opt-in transcription"| speech["Google Cloud Speech-to-Text V2"]
    mcp["MCP server (Phase 7)"] -.-> core
    jobs["Jobs: migrate, prune-checkpoints"] --> core
```

- **Postgres is the only source of truth.** It holds financial records, submitted chat messages,
  the audit log and workflow checkpoints.
- **Redis accelerates reads and coordinates requests.** Postgres still serves ledger reads during
  an outage. Transcription pauses until Redis can enforce request limits.
  [Failure behaviour](#failure-behaviour).
- **The browser only talks to the web origin.** `/api/*` is forwarded to FastAPI, so the
  session cookie is first-party and there is no cross-origin surface.

## Code boundaries

```text
apps/api/finance_api        HTTP only: routing, auth dependencies, error envelope, SSE
        │
backend/finance_core
  ├── agents/               chat turn lifecycle, LangGraph runtime, checkpointer, retention
  ├── workflows/            the graph: nodes, state, drafts, questions, reconciliation
  ├── llm/                  provider-neutral client, Gemini, rules engine, resilience
  ├── speech.py, google_speech.py
  │                         bounded audio decoding and Speech-to-Text adapter
  ├── transactions/ accounts/ merchants/ friends/ reports/ categories/ users/ auth/ conversations/ audit/
  │                         domain services (no HTTP, no LLM, no LangGraph)
  ├── email_sender.py       the EmailSender interface and the console sender
  ├── cache/ database/ observability/
  └── money.py dates.py ids.py clock.py errors.py config.py
```

import-linter enforces two rules in CI:

1. `finance_core` never imports `finance_api`, FastAPI or Starlette.
2. Domain services never import the workflow, agent or LLM layers.

So every capability is an ordinary async service method that takes a `UserContext`. REST
routes, graph nodes and future MCP tools all call the same methods, and authorization lives
in one place.

## Data model

Five Postgres schemas, each owned by one module:

| Schema | Tables | Notes |
| --- | --- | --- |
| `identity` | `users`, `financial_profiles`, `auth_sessions`, `password_reset_tokens` | Profile holds base currency, timezone, formatting locale and assistant language. Sessions and reset links store the token's SHA-256 hash |
| `ledger` | `categories`, `transactions`, `accounts`, `credit_card_bills`, `bill_payment_overrides`, `debt_plans`, `merchant_rules`, `friends`, `friend_invites`, `shared_expenses`, `shared_expense_shares`, `settlements`, `notices` | Balances use account anchors and ledger movements. See [Accounts and transfers](#accounts-and-transfers) and [Credit card bills and loan plans](#credit-card-bills-and-loan-plans) |
| `chat` | `conversations`, `messages` | The transcript, including the structured UI each assistant message rendered |
| `audit` | `audit_events` | Written in the same database transaction as the change it records |
| `agent` | LangGraph checkpoint tables | Working memory for unfinished turns. Safe to prune |

Conventions:

- **Ids** are UUIDv7: time-ordered, so inserts stay index-friendly, and they are safe to
  expose.
- **Money** is an integer in minor units (`amount_minor`) plus an ISO 4217 `currency`.
  Precision comes from an exponent table (JPY 0, INR 2, KWD 3). Input with more precision
  than the currency allows is rejected, never rounded. Formatting (₹1,23,456.78) happens at
  the edge, using Babel.
- **Dates:** a transaction stores `occurred_on DATE` in the user's own calendar. "Today",
  "last month" and "this week" resolve deterministically in the user's timezone, from an
  injected clock, so tests can pin time.
- **Transactions:** the type is `expense`, `income` or `transfer`. A row is soft-deleted
  (`deleted_at`) and can be restored. It carries an optimistic-lock `version`, a `source`
  (chat, manual, import or api) and an optional `source_ref` pointing at the originating
  chat message or statement import.
- **Accounts:** an `accounts` row has a name (1-60 characters), a kind (`bank`,
  `credit_card`, `wallet`, `cash`, `other`, `loan`), a fixed currency, an archived flag and
  an optional opening balance with its date. A partial unique index enforces case-insensitive
  names among a user's active accounts. Each user can have up to 50 active accounts.
- **Transaction accounts:** `transactions.account_id` is optional on an expense or income
  (where the money left, or arrived) and `to_account_id` is set only on a transfer. Check
  constraints in the database hold the rules: a destination account only on a transfer, and
  a transfer has both accounts, different from each other, and no category. These two
  columns and the category reference use the default `NO ACTION`, so a later cascading user
  deletion still works.
- **Merchant rules:** one `merchant_rules` row per (user, type, merchant key): the
  merchant's latest spelling, the category, a use count and when it was last used. The
  merchant key is the name case-folded, with punctuation removed and spaces collapsed, so
  "SWIGGY" and "Swiggy!" are one rule. Expense and income rules are kept apart.
- **Reset tokens:** `identity.password_reset_tokens` holds the SHA-256 of a reset token, its
  expiry (30 minutes), when it was used and the requesting IP. The token itself is never
  stored.
- **Friends and sharing** (migrations `0008` to `0011`): a `friends` row is one user's own
  entry for a person (name, optional email, `linked_user_id`, archived flag); two linked users
  each hold a row for the other. `shared_expenses` holds the whole bill (total, currency,
  date, payer) and `shared_expense_shares` one row per person. `settlements` records money
  handed between the recorder and one friend, and `notices` holds the "Shared with you"
  items. Friend names may repeat, but an active email is unique per user. See
  [Friends, shared expenses and settlements](#friends-shared-expenses-and-settlements).
- **Idempotency:** `UNIQUE (user_id, idempotency_key)` with
  `INSERT … ON CONFLICT DO NOTHING`, then the existing row is returned. A retry returns
  200 with the original row instead of creating a duplicate.
- **Statement imports:** the ledger stores `statement_imports`, `statement_import_rows` and
  `statement_layouts`. See [Statement imports](#statement-imports) for their lifecycle.
- **Hot-path index:** `(user_id, occurred_on DESC, id DESC) WHERE deleted_at IS NULL`. It
  serves listing, keyset pagination and the period sums behind every summary.

## A chat turn, end to end

```mermaid
sequenceDiagram
    participant B as Browser
    participant A as FastAPI
    participant C as ChatService
    participant G as LangGraph (finance-v1)
    participant P as Postgres
    participant L as Gemini

    B->>A: POST /conversations/{id}/messages/stream {clientMessageId, input}
    A->>C: prepare()
    C->>P: ownership · replay check (clientMessageId) · crash recovery
    C->>C: rate limits · per-conversation lock · validate answer vs pending question
    C->>P: save user message
    A-->>B: 200 text/event-stream: turn.started
    A->>C: execute() in its own task
    C->>G: run, or resume with Command(resume=answer)
    G->>L: understand (structured output)
    G->>G: reconcile with rules engine, build drafts
    alt something is missing or a liability write needs confirmation
        G-->>C: interrupt(question)
    else read request
        G->>P: read authoritative balances, dues, or other results
    else complete
        G->>P: save ledger records + audit in one DB transaction
    end
    C->>P: save assistant message (text + UI)
    C-->>B: status · text.delta · interaction · turn.completed
```

What makes this robust:

- **All errors that can be known before streaming** (404, 409, 422, 429) are raised in
  `prepare()`, so they come back as proper HTTP statuses, not as events inside a 200
  stream.
- **The turn runs in its own task.** If the browser disconnects, the turn still
  finishes, and the reply is there on reload.
- **Retries are safe.** The client generates `clientMessageId` once per message and reuses
  it on retry. A finished turn is replayed as a single `turn.completed` event, never run
  twice.
- **One turn at a time per conversation.** A Redis lock prevents double-texting from racing
  the same workflow thread. A second concurrent message gets a 409.
- **Crash recovery:** if the graph finished but the process died before the transcript
  write, the checkpoint's `last_message_id` lets the next request detect this and recover.
- **Streaming survives proxies.** Event streams send
  `Cache-Control: no-store, no-transform`, which stops proxies (including Next.js's gzip
  on the rewrite) from buffering them.

Event types (`TurnEvent` in the OpenAPI document): `turn.started`, `status`, `text.delta`,
`interaction`, `turn.completed`, `error`. Interactions are typed UI payloads:
`clarification`, `confirmation`, `transactions_saved`, `summary`, `report`, `liability`,
`transaction_list` and `suggestions`. The web app renders each one as a card. Answers come back as
`{"type": "interaction_response", …}` and are validated against the pending question
before the workflow resumes.

## The workflow

```text
START -> understand --+--> prepare_record <--> clarify (interrupt)
                      |    prepare_record --> save --> respond --> END
                      +--> summarize / report / search / settle / balances --> respond
                      +--> liability_read --> respond or clarify --> liability_read
                      +--> liability_prepare --> clarify --> liability_prepare or liability_save
                      |    liability_save --> respond
                      +--> respond
```

`settle` records a settlement through `SettlementService`; `balances` answers "who owes whom"
from `FriendService.list_friends`, whose balances are computed in SQL. The model only reads
the words: "paid X N" becomes a settlement only when `workflows/settling.py` finds X among
the user's friends, no purpose ("for his old phone") and a non-zero balance in that currency.
Otherwise it goes on as an expense with X as merchant. `settle` has no retry policy because a
settlement has no idempotency key; the chat layer already replays a retried message id.

**State rules** (`workflows/state.py`):

- State holds plain JSON values only. Checkpoints stay small, deserialisation runs in
  strict mode (`allowed_msgpack_modules=None`), and schema evolution is just "read with
  defaults".
- Every key has exactly one writer per step, so the state needs no reducers.
- Identity (user, conversation, timezone, today's date) lives in `TurnContext`, LangGraph's
  `context_schema`, never in state. A node cannot change who it acts for, and identity is
  not copied into every checkpoint.

**Checkpointing and durability.** An `AsyncPostgresSaver` writes to the `agent` schema
with `durability="exit"`, which means one checkpoint write per turn instead of one per
step.

The write paths use stable identifiers to resume safely.

- Draft ids are derived deterministically from `(message_id, index)`.
- `save` checks `source_ref` before inserting.
- Liability writes bind the reviewed draft to its operation id. Domain writes and audit records
  commit together, so an interrupted save can recover the recorded operation.

If a process dies mid-turn, the retry re-runs the turn from the last checkpoint and lands on
the same rows.

**Clarification** uses `interrupt()`. Rounds are bounded (`AGENT_MAX_CLARIFICATION_ROUNDS`,
5), and a pending question expires after `AGENT_PENDING_TTL_HOURS` (24). If the user types
something unrelated instead of answering, the draft is abandoned explicitly rather than
being silently guessed.

**Versioning.** Node names and state keys are persisted, so renaming one is a migration:

1. Bump `GRAPH_VERSION`.
2. Route new threads to the new graph.
3. Let old threads drain.

**Retention.** Checkpoints are working memory, not records: the transcript is in
`chat.messages` and the money is in the ledger. `manage prune-checkpoints` drops threads
inactive for 30 days, and should be scheduled daily.

## Friends, shared expenses and settlements

[ADR 0001](adr/0001-shares-are-each-users-own-expense.md) is the rule everything here follows:
a share is an ordinary expense in each user's own records.

**Who can see what.** The shared expense, its shares and settlements are visible only to their
participants. Each participant who is a user gets an expense transaction for their own share,
linked to the shared expense by `transactions.shared_expense_id`. Summaries, category totals
and search add up shares with no change, and a friend's category, account tag and notes stay
their own. The rule "another user's row is a 404" still holds: a participant reads a shared
expense through a view that uses their own names for people, never the recorder's friends list.

- **Friends and invites** (`friends/service.py`). A friend is a name and an optional email. If
  the email belongs to a user, an invite is created. It is matched by email, so one for a
  person who has not signed up yet needs no hook at sign-up. Statuses are pending, accepted,
  declined and cancelled; changing a friend's email cancels the old invite and sends a new
  one. Accepting links both friend rows (`linked_user_id`) and brings over shared expenses
  already recorded between the two, once. A linked friend's email cannot change (409
  `friend_linked`). A friend who is in a shared expense is archived on removal, not deleted.
- **Shared expenses** (`friends/shared_expenses.py`). The recorder gives the total, the payer
  (the recorder unless a friend paid) and the split. `friends/splits.py` does the arithmetic on
  integer minor units: equal, with the payer's share taking any leftover unit, or exact amounts
  that must add up to the total. When a friend paid, only the recorder and that friend take
  part. Creating, editing or deleting one writes every participant's share transaction in the
  same database transaction as its audit event. Editing is a full `PUT` of the bill and split.
  A share transaction's amount, currency, date and type are read-only through the transaction
  endpoints (409 `shared_expense_locked`). Deleting is a hard delete of the bill, its shares
  and the share transactions; the audit log keeps the snapshot.
- **Linked friends** (`friends/share_delivery.py`). A linked friend's share lands in their
  records at once. Their category is the first that applies: their own merchant rule, their
  category with the same slug as the recorder's (built-in ones only), then "Other". The
  recorder's account and notes are never copied, and the share does not teach the friend's
  merchant rules.
- **Balances** (`friends/balances.py`). Every share and settlement is one signed line in a
  single SQL query; a balance is the sum per friend and currency, and a friend's history is the
  same lines listed by date, so the two cannot disagree. A linked friend's own records add
  mirror lines, so both sides show the same number. Balances are per currency (no conversion)
  and zero balances are left out. `GET /friends` carries the balances and `GET /friends/{id}`
  the history.
- **Settlements** (`friends/settlements.py`). "Jaymin paid me 500" or "I paid Jaymin 500". A
  settlement is not a transaction, so it is never spending or income. It may carry the
  recorder's account. A linked friend can tag their own side through the settlement account
  endpoint. A payment larger than the balance carries `exceedsBalance: true` and a warning.
  Settling with an archived friend returns 404.
- **Notices** (`friends/notices.py`). `NoticeWriter` adds a row in the caller's own database
  session, next to the audit event, so a notice exists exactly when the change committed. A
  notice stores facts (kind, actor name, friend, subject, amount); the sentence is worded when
  it is read, in the reader's locale. They are in-app only: `GET /notices` and
  `POST /notices/read`.

### Settlements and balances in chat

Shared expenses in chat are described under [Shared expenses in
chat](#shared-expenses-in-chat). Prompt `understand_v4` adds two intents and a flag:

- **`record_settlement`** (`settle` node, `workflows/settling.py`). The model only reads the
  words. "X paid me N" is always a settlement. "I paid X N" is one only when X is one of the
  friends, no purpose is given ("for his old phone"), and the balance with X in that currency
  is not zero; otherwise it goes on as an expense with X as merchant. The node calls
  `SettlementService.create`, so a linked friend gets a notice with no extra work. A name that
  matches no friend, or several, gets a plain reply (add the friend, or say the full name) and
  nothing is saved.
- **`balance_question`** (`balances` node). "Does Jaymin owe me?" and "who owes me?" are
  answered from `FriendService.list_friends`, whose balances come from SQL. The reply is text
  only, no card.
- **`shared` on search.** "Show my shared expenses" reuses the transaction list through a
  `shared_only` filter on `TransactionQuery`.
- The offline parser reads the same phrasings (`llm/sharing.py` and `llm/settling.py`), so a
  degraded turn still works.

## Merchant rules

MoneyMoney remembers the category you use for each merchant (`merchants/`).

- **Learning** happens in `TransactionService`, in the same database transaction as the
  save, so every path teaches: a chat save, `POST /transactions`, and a `PATCH` that
  changes the category or the merchant. It upserts the rule for (type, merchant key) and
  bumps its use count. Only a newly inserted row teaches, so an idempotent replay teaches
  nothing. Nothing is learned from a transaction with no merchant, from a transfer, or from
  the fallback categories ("Other", "Other income"), so "I don't know" never becomes a rule.
- **Category precedence** for a chat draft (`workflows/category_choice.py`), highest first:
  1. a category you picked in a clarification;
  2. a category you named in the message (the model's suggested category counts as named
     when its name, or a distinctive word of it, appears as a whole word in your message);
  3. the merchant rule;
  4. the model's suggested category;
  5. otherwise, a clarification.

  In one sentence: if you pick or name a category, I use it; otherwise I use what you used
  last time for that merchant; otherwise I guess, or ask. The draft records which level
  chose the category (`category_source`), so the reply can say "Filed under Office meals, as
  before for Swiggy." A rule whose category is archived is ignored.
- **A guess is learned only for a new merchant.** A rule outranks the model's guess, so a
  guess can only become a rule for a merchant that had none, and a correction always wins.
- **Settings** use `GET /api/v1/merchant-rules` (filters `type` and `q`, most recently used
  first, keyset pagination), `PATCH /api/v1/merchant-rules/{id}` to change the category (not
  to "Other" or "Other income": forget the rule instead) and `DELETE` to forget it. Forgetting
  does not switch learning off: the next save for that merchant teaches a new rule. Changing
  and forgetting are audited (`merchant_rule.changed`, `merchant_rule.forgotten`); automatic
  learning is not, because the save that caused it already is.

## Accounts and transfers

- **Accounts** are managed with `GET`, `POST` and `PATCH /api/v1/accounts`. The list is not
  paginated (50 active accounts at most), shows active accounts first and then by name, and
  `includeArchived=true` adds the archived ones. A duplicate active name is 409
  `account_exists`; the limit or an unsupported currency is 422. There is no delete. An
  archived account stays on its past transactions but cannot be picked for new ones.
- **Tagging.** An expense or income may carry an account, even one in another currency (a
  card used abroad). The transactions list filters on `accountId`, which matches either end
  of a transfer.
- **Transfers** are `type: "transfer"` on the normal transaction endpoints. `accountId`
  (from) and `toAccountId` (to) are required and must differ, there is no category, and the
  amount's currency must equal both accounts' currency. There is no currency conversion.
  Errors name the field: `accountId`, `toAccountId`, `categoryId` or `currency`. Changing a
  transaction's type clears the fields that no longer apply, and the result must satisfy
  the new type's rules or the edit is a 422.
- **Reports.** Summaries, category totals and the monthly tally leave transfers out of
  income and expense; tests pin that.

### Opening balances and cash effects

An account's opening balance, called `balanceAnchor` in the API, is a signed amount in
the account's currency at the start of a local date. Asset accounts use positive for
money held and negative for an overdraft. Credit cards and loans are liability accounts.
They use positive for money owed and negative for a credit balance. Setting, clearing
or correcting an existing anchor through the account update endpoint requires the
observed `expectedUpdatedAt` and records the change in the audit log.
[ADR 0003](adr/0003-account-balances-use-anchors-and-cash-effects.md).

`AccountBalanceService` reads user-scoped cash effects from the opening date through the
user's local today. It adds incoming cash and subtracts outgoing cash for assets, and
reverses that effect for the amount owed on liabilities. The two ends of a transfer have
opposite cash effects. A shared expense moves the actual payer's full amount once and
keeps each participant's share in spending reports. A settlement moves the cash for each
side that tagged an account. Imported transfers and undo use the same live ledger rows.
Removing a movement from the live ledger removes its effect on the next read.

An account with an unset opening balance or a different-currency movement in the
calculation window has an unknown balance. `GET /api/v1/accounts/overview` groups the known
amounts by currency and names each excluded account. The Accounts page and chat leave the
totals absent for currencies where all balances are unknown. `GET /api/v1/accounts/{id}/ledger`
uses a SQL window sum for running balances and returns a bounded page with `nextOffset`.

### Credit card bills and loan plans

- A card bill records its statement period, statement date, due date, total and optional
  minimum due in the credit card's currency. The service rejects overlapping periods and
  duplicate statement dates on one card. Card purchases already contribute to balance and
  spending. The bill records the obligation separately.
- The bill payment service derives allocations from live transfers into a card. Each
  same-currency payment reaches bills already issued by its transaction date, ordered by
  earliest due date then bill id. The service reserves eligible manual allocations before
  applying automatic allocations. Unallocated excess still reduces the amount owed on the
  card. Editing, deleting or restoring a bill or transfer is reflected on the next allocation
  read. The service reads bills and payments in one database snapshot and caps contributions
  by the payment and the bill total. It computes payment status and minimum-due progress from
  those contributions.
- Each loan can have one plan with a lender, cadence, next due date, optional installment and
  note. A transfer out of the loan into an asset account is borrowing. A transfer from an
  asset account into the loan is repayment. The plan counts actual repayments through local
  today within the current cycle, after the previous due date and through the scheduled next
  due date inclusive. Advance and skip move the reviewed date under a lock and record an audit
  event. Interest, fees and other lender changes can be entered by correcting the account's
  opening balance from a real statement.
- Bills and plans live under `/api/v1/credit-card-bills` and `/api/v1/debt-plans`. A specific
  payment's allocation can be replaced or reset at
  `/api/v1/credit-card-bills/payments/{transaction_id}/allocations`. All routes share
  user-scoped domain services with chat.

### Shared expenses in chat

- Each extracted transaction can carry `participants` (the friends, as named, never the
  user), `payer` (a friend's name, else null for the user), `split` (`equal` or `exact`) and
  `shares` (what each person had, the user as "me"). The offline parser (`llm/sharing.py`)
  reads "me and X spent N on Y, split it", "X paid N for Y, split it", "me, X and Z spent N",
  and "dinner N with X, I had A and he had B".
- The draft keeps one `DraftPerson` per friend. Names resolve like account names
  (`friends/names.py`): exact ignoring case, else word containment. Several matches ask which
  friend (options show emails); no match asks "Add X as a new friend?", and the friend is
  created at save only if the user agreed. A friend who paid can only share with the user,
  so more people ask the user to narrow it down. Exact amounts that do not add up ask again.
- Save goes through `SharedExpenseService.create`, keyed by the chat message in
  `source_ref`, so a retried message finds the share it already saved. The model never
  calculates a share: `friends/splits.py` does, and the save card shows its figures.

### Accounts and transfers in chat

- The understanding schema has `transfer` as a type and two account fields on transactions.
  `account` is the account a payment left or an income reached. `toAccount` is the destination
  of a transfer. The active account names go into the model request alongside categories.
- **The offline parser** reads "transfer/transferred/moved X from A to B", "withdrew X (from
  A)" (to the cash account). "Paid X credit card bill (from A)" uses the confirmed liability
  transfer path described below.
  "sent X from A to B" is a transfer only when both ends are named: "sent 500 to Ramesh"
  stays an expense, and an ordinary bill ("electricity bill 1200") stays an expense.
- **Names resolve** against the user's active accounts (`accounts/names.py`): an exact
  name, ignoring case, wins; otherwise the one account whose words contain the name's words
  or are contained in them ("HDFC" and "HDFC Savings"); a bare kind ("cash") means the only
  account of that kind. Several matches, or none, lead to a clarification.
- **A transfer draft** has no category, merchant or payment method. Its clarifications come
  in this order: amount, amount confirmation, currency, from account, to account, date. The
  account questions offer the user's active accounts, most used first, and accept a typed
  new name. A new account is created at save, in the base currency, with its kind guessed
  from the name: "cash" is cash; "credit" or "card" is a credit card ("debit" is a bank);
  Paytm, PhonePe, GPay, Amazon Pay, MobiKwik and "wallet" are wallets; anything else is a
  bank. Choosing the same account for both ends asks again.
- **Expenses and income** are tagged with an account only when the user names one that
  resolves to exactly one active account. The assistant never asks about accounts for them.
  A name that matches none or several is left untagged, and the reply says "I couldn't
  match “X” to one of your accounts, so I saved it without an account." A "from X" or
  "into X" phrase that names one of the user's accounts is the account, not the merchant
  (reconciliation repairs this after the model); "from Nike" stays a merchant.
- **Replies** show "HDFC → Paytm Wallet" for a transfer and "from HDFC" ("into HDFC" for
  income) for a tagged transaction. Chat search accepts transfers as a type, and chat
  summaries keep leaving them out.

### Balances and obligations in chat

The typed liability intents cover named balances, positions by currency, next payments, new
and edited card bills, loan plans, borrowing and repayment. The deterministic parser grounds
account choices, dates and amounts in the current message. Ambiguous requests use the
existing scoped clarification UI. The workflow confirms each bill, loan plan or liability
transfer before saving and checks that its reviewed accounts and obligation are still
current. Card payments and loan transfers save through the existing transfer service.

Version 1 `liability` interactions persist a bounded snapshot of exact account or due values.
The fixed card renders per-currency balances, obligation dates and statuses, and links to
Accounts. Opening the link reads the current ledger. Old chat cards keep the values shown at
the time of the turn.

## Monthly reports and saved categories

- `GET /api/v1/reports/months` aggregates live income and expenses by transaction
  month and currency. A month opens the existing detailed report or its dated ledger.
- Saved category suggestions run locally against unedited, automatically labelled
  rows. Applying a selection rechecks it under a lock, audits each change and
  invalidates report caches. Edited entries, transfers and explicit picks are excluded.

## Statement imports

- The web client uses PDF.js to open text PDFs locally, including password-protected
  files. It reads up to 300 pages, maps table coordinates to date, description,
  reference and debit or credit, and checks consecutive running balances where
  present. Only the extracted rows enter the normal CSV preview and categorization
  pipeline. The original PDF and password stay in the browser. Review row counts,
  dates and amounts before confirming. Scans and unrecognized layouts require a bank
  export with selectable text or a structured spreadsheet.

- The `imports` domain module reads bank and card statements into one account per import.
  CSV and read-only Excel readers find the table beneath account details. The request limit
  is 5 MB and 5,000 data rows. Files are processed in the request and the original bytes
  are discarded. Switching worksheets requires resending the original workbook, which the
  service checks against the digest saved with the preview.
- `statement_layouts` remember the header signature, column positions, date order and
  worksheet per account. A new layout or changed headers require confirmation. Including
  blank header positions in the signature protects against columns shifting silently.
- `statement_imports` record the account, status and preview revision. `statement_import_rows`
  hold the parsed rows and the cells needed to apply a corrected layout. A preview expires
  after 24 hours. The API sweeps expired previews at startup and every 15 minutes. The
  `prune-import-previews` management command runs the same sweep for a scheduled job.
  Confirming clears the raw cells and saves selected rows in one commit with audit events.
  The transaction source is `import` and its source reference is the import id. Preview
  changes advance the revision so a stale tab cannot confirm unseen rows.
- A row fingerprint covers account, date, amount, direction, normalised description and its
  occurrence among identical rows. The transaction idempotency key prevents an exact
  reimport from adding rows a second time. Undo soft-deletes the transactions the import
  created and frees their fingerprints for a later import.
- SQL matches an eligible preview row to a live transaction in the same account on date,
  amount and direction, excluding fingerprints already saved from the statement. Each
  transaction is suggested once per statement. The preview shows its description and
  source and leaves the likely duplicate unticked for review.
- Pure rules extract a merchant from the narration. An active merchant rule supplies the
  category first. Local matches handle known brands and payment aliases. Gemini labels the remaining rows in batches of 50 using short redacted
  text and the row direction. The response supplies only row positions and category slugs.
  Unknown labels, provider failures and timeouts use the offline parser's
  keyword categories. The preview shows each category's source. Only a user's category
  choice teaches a merchant rule on confirmation.
- The preview suggests transfers from account names, card payments or self-transfer
  wording. It matches a live transfer with the same currency, amount and ordered account
  pair within three days. Each confirmed statement side can link to one canonical transfer
  through `statement_transfer_sides`. Confirm and undo serialize per user and recheck
  matches before saving. Undoing a linked statement releases its side. Undoing the statement
  that created the transfer soft-deletes it and releases its links. Reports leave transfers
  out of spending and income totals.

## Understanding messages (LLM layer)

- `LLMClient` is a two-method protocol: `understand()` returns structured output, and
  `stream_reply()` returns text. Gemini and the offline rules engine both implement it.
- **Gemini:** `gemini-3.5-flash-lite` with thinking level `low`, using JSON-schema
  structured output. Prompts are versioned files (`llm/prompts/`), and the version is
  logged with every call. `understand_v6` adds typed account and liability intents to the
  existing report, settlement and transaction paths. The context block stays first and older
  prompt versions are kept alongside it.
- **Reconciliation** (`workflows/reconcile.py`): the model's output is merged with the
  deterministic rules parse. This step:
  - fills gaps
  - merges split fragments
  - drops duplicate drafts
  - resolves relative dates in code
  - maps a "fallback" category to *unknown*, so the user is asked instead of a category
    being invented
- **Guards:** an amount the model inferred, rather than read from the text, must be
  confirmed. Replies are checked so they never state a number the system did not compute.
- **Resilience:** per-attempt timeout, one retry, and a total budget of 20 s. After that,
  the turn falls back to the rules engine (`degraded: true` in the message metadata).
- **Why these settings:** they were chosen from the eval set (`tests/evals`, repeated live
  runs).

  | Setup | Accuracy | Latency | Verdict |
  | --- | --- | --- | --- |
  | flash-lite + `minimal` | 51% | | Rejected |
  | flash-lite + `low` | 87% | | |
  | flash-lite + `low` + reconciliation | 78/78 | p50 1.26 s, p90 1.65 s | Chosen |
  | 3.8-flash | 100% | 35 s tail | Rejected for chat |

  Prompt context must stay at the top of the prompt: moving it last made the model return
  nulls.

  `understand_v2` was measured the same way, over repeated live runs, and stayed at Phase 1
  accuracy with no latency regression (see the [Phase 2 report](phase-2-report.md)). One
  request proves nothing, so a prompt change is always judged over several runs.

The LLM interprets intent. Ledger services derive monetary results from stored records.

### Assistant language and voice

The profile's `assistantLanguage` gives new conversations their default independently of the
locale that formats money and dates. Clear language in a sent text selects the language for
the turn. Ambiguous follow-ups and button responses use recent conversation history. The
effective language lives on the saved messages, so replay, recovery and speech synthesis can
reuse it. Owned translations cover chat questions, confirmations,
receipts and voice feedback. The language prompt `understand_indian_v1` supplements the typed
schema for Hinglish, Gujarati or input with Indic characters. The rules engine normalizes
Devanagari and Gujarati digits plus a bounded set of number words and fractions. Account and
merchant names remain user data. Ambiguous financial wording goes through clarification.

The voice route is one authenticated request before chat. The browser probes its
`MediaRecorder` formats, requests microphone access on press and computes the recording
display locally. It sends one multipart clip and the chosen recording language to
`POST /api/v1/voice/transcriptions`. A bounded in-memory reader and FFmpeg verify the media
type and decoded duration. Accepted formats are WebM/Opus, Ogg/Opus and MP4/AAC, up to
45 seconds and 8 MB. The decoder sends mono 16 kHz PCM to a `SpeechTranscriber`.

The Google adapter uses Speech-to-Text V2 synchronous recognition with Chirp 3 in `eu` or
`us`, configured through `VOICE_LOCATION` and `VOICE_MODEL`. The recording language
maps to `en-IN`, `hi-IN`, `gu-IN` or provider auto-detection. Its credentials come from Application Default
Credentials on the configured `GCP_PROJECT`. The provider deadline defaults to 15 seconds.
`VOICE_ENABLED=false` keeps the control and recognition path off.

The response returns the candidate text, recording language, measured duration and request ID.
The composer displays the detected language for automatic recognition. When a Hindi
or Marathi result contains distinctive phonetic Gujarati words, the adapter retries
the original audio once with Gujarati under the same timeout. This can incur a second
recognition charge. Other non-Gujarati automatic results offer a manual Gujarati retry
until the transcript is edited, discarded or sent. The browser keeps the clip in memory
only for this review or a pending retry.
The browser opens it in the chat composer for editing, discarding or sending. Only **Send**
submits the text through the existing chat endpoint, with the same validation, confirmation
and replay behavior as typing. Any typed draft is available again after sending or discarding
the reviewed transcript.

The browser and API keep audio in memory. A retryable error can retain the clip in the active
tab until retry, re-record or cancellation. A disconnected upload or recognition request stops
the API's work and releases the temporary audio. MoneyMoney sends audio to Google for
recognition. It discards temporary audio and unsent text on the server after the request.
MoneyMoney's voice log records outcome and, when available, chosen language, input byte
count, decoded duration and provider latency. Its request logs, metrics, error reports,
Postgres and object storage exclude audio and candidate text. Submitted text follows
ordinary chat history retention.

With `VOICE_OUTPUT_ENABLED=true`, `POST /api/v1/voice/messages/{message_id}/speech` reads
one of the signed-in user's completed assistant replies and sends its text and effective
language to Google Cloud Text-to-Speech. Synthesis has its own per-user and per-IP rate
limits. The response is a private, uncached MP3. The browser keeps one playback request
active and releases its audio when playback ends, recording starts or chat leaves view.

## Financial correctness

- **Totals are SQL sums** over live rows, grouped by currency, inside the period resolved
  in the user's timezone. Different currencies are never added together: the profile's base
  currency is a default, not an exchange rate. [ADR 0002](adr/0002-monetary-totals-stay-per-currency.md)
  records the reproducibility requirements for any future conversion. Transfers are excluded from
  income and expense, so paying a
  credit card bill from a bank account is not counted twice.
- **Every summary states its period and label** ("October 2026", 1–26 Oct), so the user can
  see exactly what was counted.
- **Edits use optimistic locking.** A stale `version` gets a 409, never a silent overwrite.
  Deletes are soft, with restore. Every create, update, delete and restore writes an
  audit event in the same database transaction.
- **Duplicates are prevented at three levels:** the client idempotency key, deterministic
  draft ids with a `source_ref` check, and a duplicate guard in reconciliation.

## Redis

| Use | Key idea | If Redis is down |
| --- | --- | --- |
| Summary cache | Key includes a per-user **data generation**, which every write bumps. Stale entries are never read; they simply expire | Computed from Postgres every time |
| Auth and chat limits | Fixed windows for login, registration and chat | Requests continue and the outage is logged |
| Voice limits | Fixed windows per user and client IP before body reads. Defaults are 4/minute and 30/day per user, 20/minute and 300/day per IP | Voice returns a retryable 503 to contain provider cost |
| Conversation lock | `SET NX` with a token; released only by its owner | Proceeds unlocked (logged). Saves are idempotent, so the worst case is a 409 later |

A circuit breaker stops the app from waiting on a dead Redis, and socket timeouts are
500 ms.

## Auth and security

- **Server-side sessions.** The client gets an opaque 256-bit token in the `mm_session`
  cookie (HttpOnly, SameSite=Lax, Secure in production) or as a Bearer token for API
  clients.
  - Only its SHA-256 is stored.
  - Expiry slides to 30 days with activity, capped at 90 days absolute.
  - Logging out revokes the session server-side, so it stops working immediately.
- **Signed-in devices** (Settings → Security). `GET /api/v1/auth/sessions` lists the user's
  active sessions with a device label ("Chrome on Windows", "API client"), IP address, last
  activity and `isCurrent`. `DELETE /api/v1/auth/sessions/{id}` signs one out (revoking the
  current one is a logout) and `POST /api/v1/auth/sessions/revoke-others` signs out all the
  rest. Another user's session id is a 404. The label comes from a small user-agent reader
  (`auth/devices.py`) with no extra dependency.
- **Changing the password** (`POST /api/v1/auth/password`) checks the current password and
  the password policy, and that the new one differs. It rehashes with Argon2id, signs out
  every other session and keeps this one. It is rate-limited like login, so a stolen
  session cannot be used to guess the password.
- **Passwords** use Argon2id, hashed in a worker thread behind a semaphore so that login
  bursts cannot starve the event loop.
- **Password reset** (`auth/password_reset.py`) emails a link to
  `<WEB_BASE_URL>/reset-password#token=…`; the token sits in the URL fragment, so it never
  reaches a server log or a Referer header.
  - The request always gets the same 202, and the account lookup and email happen after
    the reply, so neither its body nor its timing shows whether an account exists. It is
    rate-limited per email (hashed) and per IP.
  - Only the token's SHA-256 is stored. A link works once, for 30 minutes, and a newer
    link replaces it. One atomic UPDATE checks and claims it, so two uses cannot both win.
  - Using it (`POST /api/v1/auth/password-reset/confirm`) sets the password and signs out
    every session in one transaction. An unknown, used or expired link is 422
    `reset_link_invalid`.
  - Requests are `POST /api/v1/auth/password-reset`. The limits are
    `RATE_LIMIT_PASSWORD_RESET_PER_EMAIL_PER_HOUR` (5) and
    `RATE_LIMIT_PASSWORD_RESET_PER_IP_PER_HOUR` (20).
  - Email goes through `EmailSender` (`email_sender.py`). Until a provider is chosen the
    console sender prints the email locally and, in production, sends nothing and never
    logs the link.
- **Audit.** Security events are audited: `auth.session_revoked`,
  `auth.other_sessions_revoked`, `auth.password_changed`, `auth.password_reset_requested`
  (only for existing accounts) and `auth.password_reset`.
- **Origin check.** Writes authenticated by cookie must come from an allowed origin. This is
  the CSRF defence alongside SameSite.
- **User isolation:** every query is scoped by the authenticated `user_id`. Integration
  tests assert that one user cannot read, change or even detect another user's data (404,
  not 403).
- **Logging:** request logs carry the method, path, status, duration and request id. Query
  strings and message text are never logged.
- **Security headers** (nosniff, frame DENY, referrer policy, HSTS when secure) are set on
  every response. API responses send `Cache-Control: no-store`.
- **Containers** run as non-root users. In the API image the code is owned by root and is
  read-only to the service user.

## API conventions

- Versioned under `/api/v1`, and documented by OpenAPI. In TypeScript, response fields are
  always required (null when absent), so the web app never has to guess whether a field
  might be missing.
- **Error envelope everywhere:** `{"error": {"code", "message", "requestId", "details"}}`.
  Validation errors never echo submitted values. A database outage returns 503 with
  `Retry-After`.
- `X-Request-ID` is accepted (or derived from Google's trace header) and returned on every
  response.
- Most paginated lists use a keyset `cursor`. Statement preview rows and account movement
  history use offsets.
- `POST /transactions` accepts an `Idempotency-Key` header.
- **Health:** `/healthz` reports liveness without touching dependencies. `/readyz` requires
  Postgres; when Redis is down it still returns 200 but reports `degraded`.

## Web app

- Next.js 16 (App Router, Cache Components, partial prerendering) with React 19 and
  Tailwind 4. Server state lives in TanStack Query.
- API calls use `openapi-fetch` with types generated from the OpenAPI document, so a
  contract change shows up as a compile error.
- `proxy.ts` only routes optimistically (signed-out visitors go to `/login`). The API
  remains the authority on every request.
- Settings is a stack of independent sections sharing one frame: Profile, Appearance,
  Accounts, Merchant rules and Security. The signed-out pages `/forgot-password` and
  `/reset-password` serve the reset flow.
- The transactions page has an account filter and a type filter that includes transfers. Its
  add/edit dialog shows From account and To account when the type is Transfer.
- The chat view consumes the SSE stream and renders typed interaction cards. A running
  "tally" strip shows this month's totals and refreshes after each save.
- **Accounts** groups known positions by currency and names excluded accounts. An account
  deep link opens its anchor, history and, where relevant, bill or loan details.
- The voice control uses same-origin microphone permission on HTTPS or localhost. It
  displays recording frequencies in the composer and hands the reviewed result to the
  same text submission code as keyboard input.

## Reports and transaction drill-down

The authenticated Reports page consumes `GET /api/v1/reports/overview`. Its period and currency
selection live in the URL. The server owns monetary totals, comparisons, category shares,
merchant grouping and display formatting; the browser only scales those values into SVG/CSS
geometry. Income and expense trends use different shapes and line patterns, and every chart
has an expandable table with exact values. Charts and tables link to the same transaction filters.

Transaction URLs restore dates, type, category, account, currency and search. Report drill-down
also supports `uncategorized=true`, `merchantKey` and `otherMerchants=true`. These exact merchant
filters do not use the broad text search. `merchants/report_groups.py` shares Unicode case-folding,
top-ten ranking and remainder rules between reports and transaction search, preserving original
stored spellings for SQL matching. A named merchant called "Other" remains distinct from the
aggregate Other merchants bucket.

Merchant filtering first aggregates user-scoped live rows within the requested currency and
dates, then applies exact alias matching before keyset pagination. The remainder requires an
expense type, currency and explicit range of at most 1,830 inclusive days; optional category,
account and text refinements do not change which merchants constitute that report's remainder.
This adds one grouped read to a merchant-filtered transaction query, with no schema change or
external service. The local 100,000-transaction measurement and its limits are in the
[Phase 5 verification report](phase-5-report.md).

### Trusted report read path

`ReportService.overview` uses authenticated `UserContext` and user-scoped SQL to aggregate
current/category totals, equal-length previous totals, daily values and merchant totals. It
fills zero gaps and chooses daily buckets through 62 days, weekly through 366, and monthly
beyond that. The maximum range is 1,830 days and output never exceeds 120 buckets per currency.
Categories are exhaustive; merchants are the top ten plus one remainder containing unnamed
and remaining merchants. Monetary values remain exact minor units with server display strings.

Cache keys include user, ledger generation, dates, locale and base currency, under
`report-overview-v2:v1`. Writes advance the existing per-user generation. Redis read/write
failures fall back to SQL; a failed dimension query fails the whole request. A successful
response is cached with jittered TTL. Logs record range, cardinality, hit/miss and duration,
without descriptions, merchant names or amounts. This uses the existing read-committed
sessions; reports can be refreshed after concurrent ledger edits, rather than serving as an
immutable accounting statement.

Insights are typed deterministic facts: spending change, largest expense category and largest
named merchant. Their evidence includes period/currency and relevant amounts or grouping key.
Zero previous spending has a null percentage; equal maxima are labelled joint; the remainder
is never treated as a single merchant. No model generates values or insight prose. See
[ADR 0002](adr/0002-monetary-totals-stay-per-currency.md) for the per-currency policy.

### Reports in chat

The additive `report` branch in `finance-v1` is `understand → report → respond`. The model
selects only kind (`trend`, `breakdown`, `insights`), period and optional currency.
Reconciliation recognizes explicit report wording before amounts, so a period count cannot
create a transaction. Ordinary totals still use `summarize`; old graph node names remain valid.
The report node resolves bounded dates and calls the same service as REST. Invalid dates are
reported explicitly rather than silently replaced with the current month.

A persisted `report` interaction, version 1, contains one currency and a bounded preview:
up to 120 trend buckets, five categories, three merchant groups or three insights. It also
stores exact headline metrics, inclusive dates, comparison dates, available currencies,
overall transaction count, generation time and a relative Reports URL pinned to dates/currency.
Checkpoint state is plain JSON and identity stays in immutable runtime context. Retries replay
the original saved snapshot; a new question or full Reports link reads the current ledger.
The web allowlist renders one fixed card and reuses the owned accessible trend chart. No raw
model chart configuration or executable formatter reaches the browser.

At the assumed low traffic, one Postgres instance and Redis remain sufficient. Measure cold
reads again on deployment hardware and more varied merchant/category/currency distributions.
Inspect SQL plans and indexes first if p95 exceeds one second at 100,000 rows or reporting
approaches 30% of DB load; a warehouse or background pipeline is not justified yet.

## Failure behaviour

| What fails | What the user sees | Mechanism |
| --- | --- | --- |
| Gemini slow or down | Rules-engine reply or a clarification | Timeout plus total budget, then fallback. `degraded` is logged |
| Redis down | Ledger reads, Accounts and typed chat continue. Voice pauses | Cache, chat limits and locks degrade. Voice rejects requests before upload. `/readyz` reports degraded |
| Postgres down | "Can't reach your records" (503, retry) | Error envelope with `Retry-After`. `/readyz` returns 503 |
| Browser drops mid-chat turn | Reply appears on reload | An already submitted chat turn finishes and persists its reply |
| Browser drops mid-transcription | Record or retry after reconnecting | The request cancels audio decoding or recognition. Sending creates the chat turn |
| Speech provider slow, unavailable or over quota | Retry or re-record. Typed chat remains available | A bounded provider request returns a typed error. Retriable failures keep the clip in browser memory |
| Browser microphone denied, unsupported or offline | Localized recording feedback and the typed composer | Microphone access follows an explicit user press. The composer handles unsupported formats and network failures |
| Client retries a message | Same result, no duplicate | `clientMessageId` replay, idempotent saves |
| Process crash mid-turn | Next message recovers the turn | Checkpoint `last_message_id` plus idempotent save |
| Two tabs send at once | The second gets "busy, try again" (409) | Per-conversation lock |
| Turn exceeds 60 s | Retryable error event | `AGENT_TURN_TIMEOUT_SECONDS` |

API and browser suites cover the recording and transcription failures with fake Speech
providers. Chat integration tests cover retry, disconnect, crash recovery, stale interaction
answers and concurrent turns. The Postgres outage is tested at the error-mapping level.

## Deployment on Google Cloud

The application runs locally and calls Vertex AI and Google Cloud Speech-to-Text when enabled.
The table below records the earlier cloud hosting design for reference.

| Piece | Service | Notes |
| --- | --- | --- |
| Web | Cloud Run service (`apps/web` image) | Stateless, scales on requests |
| API | Cloud Run service (`apps/api` image) | `ENVIRONMENT=production`, `LOG_JSON=true`, `COOKIE_SECURE=true` |
| Migrations | Cloud Run Job, same API image, `python -m finance_core.manage migrate` | Runs before each API rollout. Expand/contract migrations only, so the old version keeps working |
| Retention | Cloud Scheduler → Cloud Run Job, `manage prune-checkpoints` | Daily |
| Routing | External HTTPS load balancer: `/api/*` → API, everything else → web | Keeps one origin for cookies. Set `FORWARDED_ALLOW_IPS` to the LB ranges, never `*` on a public service |
| Database | Cloud SQL for PostgreSQL 17, private IP, automated backups + PITR | One regional instance; HA when downtime starts costing money |
| Cache | Memorystore for Redis 7.x, private | Basic tier is acceptable because Redis is never authoritative |
| LLM | Vertex AI | The API's service account needs `roles/aiplatform.user`. No key files: ADC comes from the service identity |
| Speech | Google Cloud Speech-to-Text V2 | Opt-in. The API's ADC identity needs `roles/speech.client` on the configured project |
| Secrets | Secret Manager → Cloud Run env bindings | `DATABASE_URL`, `REDIS_URL` |
| Observability | Cloud Logging (JSON logs with request id and trace) + Cloud Monitoring | Alert on 5xx rate, p95 turn latency, `degraded` turns, Cloud SQL connections |

Settings that must be right in production:

- **`ALLOWED_ORIGINS`** must be the public origin, or every cookie write is rejected.
- **`WEB_BASE_URL`** must be the public web origin, or reset links point elsewhere.
- **Voice.** Leave `VOICE_ENABLED=false` for production until the consented accuracy
  evaluation passes. Use the container's FFmpeg when deploying. Changing `VOICE_ENABLED`
  to false pauses transcriptions and leaves typed chat available.
- **The connection budget.** Each API instance uses at most
  `DATABASE_POOL_SIZE + DATABASE_MAX_OVERFLOW + CHECKPOINT_POOL_MAX_SIZE` connections
  (10 + 5 + 5 = 20 by default). Cloud Run `max-instances × 20` must stay below Cloud SQL's
  `max_connections` with headroom. When it does not, enable Cloud SQL managed connection
  pooling (transaction mode) and keep `DATABASE_PREPARED_STATEMENTS=false`.
- **Behind a pooler, connection startup options may be rejected.** The API currently sets
  `search_path` (checkpointer) and `statement_timeout` as startup options. Behind a pooler,
  set them on the database role instead:
  `ALTER ROLE … SET search_path = agent, public; ALTER ROLE … SET statement_timeout = '5s'`.
- **Concurrency.** Cloud Run concurrency of around 40 per API instance suits a workload
  that mostly waits on the LLM. A turn holds a database connection only while it is
  reading or writing, not while it waits for Gemini.

## Scale plan

Where the system bends first, and what to do about it:

1. **LLM latency and quota.** This is the first bottleneck by far.
   - Watch: p95 turn latency, Vertex 429s, `degraded` turns.
   - Do: request a quota increase, shorten prompts (`understand` currently uses about
     2.7K input tokens), and route easy messages to the rules engine first.
2. **Database connections.** This comes before CPU.
   - Watch: Cloud SQL connections, pool wait time.
   - Do: managed connection pooling, then read replicas for summaries and search.
3. **Summary queries for heavy users.** The index already covers them.
   - Do, in order: rely on the generation cache, then a monthly rollup table maintained on
     write, then partitioning `ledger.transactions` by `user_id` hash. Only at that point
     consider sharding.
4. **Checkpoint table growth.** Retention handles this. If volume grows, partition by
   month or shorten the inactivity window.
5. **Account balances and history.** Measure current balances and paginated movement
   history at 100,000 movements per account. Inspect SQL plans, indexes and repeated reads
   first if p95 exceeds one second. Consider monthly balance checkpoints if measurement
   still exceeds that threshold after query tuning.
6. **Speech latency, quota and cost.** Track p50/p95 provider time, voice requests per user,
   failure rate and quota errors using the bounded metadata. Keep the request caps in place.
   Measure the effect of a shorter clip limit or a quota increase before considering streaming
   recognition. Release validation scores exact finance fields, account names and intent
   through both transcription and chat understanding. [Voice evaluation](../tests/evals/voice.md).

## Deliberately not doing yet

| Not doing | Why | Trigger to revisit |
| --- | --- | --- |
| Microservices | One team, one deployable; distribution adds failure modes | Separate teams needing independent deploys, or one part needing very different scaling |
| Message queue / event bus | Bounded statement imports run in the request | Larger statements or scheduled summaries |
| Scans and receipts | PDF import requires a text-based transaction table | A separate document extraction and verification flow |
| Old `.xls` workbooks | The Excel parser reads `.xlsx` | A bank without CSV or `.xlsx` export |
| Bank connections and scheduled statement delivery | Users choose the file and destination account for each import | A bank connection or scheduled import project |
| FX conversion | Totals per currency are exact; conversion needs a rate source and a policy | Users with multi-currency spending asking for a single total |
| Read replicas | One primary handles the load | Primary CPU above about 60% sustained, or summary queries above about 30% of load |
| Multi-region | 99.9% single-region is the target | Contractual availability above 99.95%, or users across continents |
| Cross-currency transfers | They need an exchange rate and a rule for which rate. Both accounts and the amount must share one currency | A decision on the multi-currency policy (Phase 5) |
| Groups | Phase 3 is between the user and individual friends. A group needs its own membership and balances across members | Users asking to split one trip across many people repeatedly |
| Percentage and share-count splits | Equal and exact amounts cover the common cases | Users asking for "60/40" or "2 shares" splits |
| Currency conversion for balances | Each balance is per currency, which is exact; conversion needs a rate source and a policy | The multi-currency policy (Phase 5) |
| Push or email notices | Notices are in-app only, shown when the friend next opens the app | An email provider exists, and users say they miss changes |
| Undo for a deleted shared expense | Deleting is a hard delete; the audit log keeps the snapshot but nothing restores it | Users deleting by mistake |
| Loan amortization, payoff estimates and generated installments | The plan records lender terms and tracks actual transfers | A separate feature to model interest and fees from verified lender data |
| Always-listening or streaming voice | A bounded recording supports short finance requests and review before submission | A measured need for longer or interactive voice sessions |
| Email provider | Only the console sender exists: it prints the email in the API log outside production and sends nothing in production | Before real users need "Forgot password?" to work |
| Two-factor sign-in | Out of scope for Phase 2; sessions and password reset came first | After an email provider exists, or an authenticator-app option is chosen |
| Hand-made merchant rules | Rules are only learned from saves; there is no "never learn this merchant" switch | Users asking to teach or block a merchant |
| Other long-term memory | The profile covers timezone, currency and locale, and merchant rules cover categories | Reporting preferences or other learned habits |
| Infrastructure as code | No cloud environment yet | First staging deployment (Terraform in `infrastructure/gcp/`) |
