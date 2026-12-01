# 07: Balances, bills and debt in chat

**What to build:** Expose the new deterministic services through the existing typed workflow in all
three assistant languages, including card-payment allocation and voice-transcript parity.

Spec: `../spec.md` → User stories; Architecture → Request walkthrough; Testing and release gates.

**Blocked by:** 01, 03, 04, 05, 06

**Status:** implemented and verified locally on `phase-6/t07-liabilities-in-chat`

- [x] Typed intents cover account-balance queries, per-currency position, recording/updating a card
  bill, recording a loan/debt plan, borrowing, repayment and next-due queries.
- [x] Existing transfer language such as “paid 15000 credit card bill from HDFC” remains a transfer
  and now allocates the payment to the correct oldest card bill after explicit confirmation.
- [x] Workflow clarifications resolve missing/ambiguous account, amount, currency, statement/due
  date, lender and source account using user-scoped options; stale answers are rejected.
- [x] Every write uses the domain service, existing turn replay/idempotency and one database
  transaction; the model never supplies a balance, allocation, status or computed due amount.
- [x] Balance and obligation replies use fixed versioned interactions with exact server values and
  deep links to the Accounts page; unknown balance remains explicit.
- [x] English, Hinglish and Gujarati typed cases produce equivalent structured outcomes and owned
  translated replies; a reviewed voice transcript produces exactly the same turn as typed text.
- [x] Retry, disconnect, restart mid-question, provider/rules fallback, multiple matching accounts,
  several currencies and another-user isolation are integration-tested.
- [x] Existing transaction, transfer, friend, import, report and ordinary-summary behavior remains
  compatible; repeated live evaluation meets the release gates.
- [x] Contracts, full backend/browser suites, API/web checks and production build pass.

## Comments

Do not add a separate voice workflow. The reviewed transcript is deliberately just another text
turn so replay, confirmation and recovery have one implementation.

Gemini 3.5 Flash-Lite passed all 36 synthetic liability cases in each of five runs,
including every exact amount and write. The compatibility runs passed 30 of 30
Indian-language cases and 59 of 60 English cases, including all report cases. The
English run missed the period on “show my transfers this month”.

Local checks passed for 934 backend tests, 45 browser tests, both container builds,
the production web build, static analysis, and OpenAPI, TypeScript, and migration
drift. The backend suite skipped two opt-in live tests. Hosted CI and the consented
voice recording accuracy gate are pending.
