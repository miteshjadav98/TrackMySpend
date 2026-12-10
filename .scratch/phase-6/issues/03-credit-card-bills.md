# 03: Credit-card bills and payment allocation

**What to build:** Track credit-card statement obligations and allocate existing card-payment
transfers without creating duplicate expenses.

Spec: `../spec.md` → Domain model and invariants → Credit-card bills; API and contract → Bills and
plans; User stories → Bills and debt.

**Blocked by:** 01

**Status:** implemented and verified locally on `phase-6/t03-credit-card-bills`

- [x] A user can create, view, update and delete a bill for their credit-card account with statement
  period/date, due date, total due and optional minimum due; currency comes from the card.
- [x] Validation rejects another user's account, non-card accounts, invalid date order, overlapping
  periods, duplicate statement dates, precision errors and minimum due above total due.
- [x] A transfer into the card can be allocated only up to its amount and only once in aggregate;
  payment and bill currencies/accounts must match.
- [x] New card-payment transfers allocate FIFO by due date across unpaid bills; excess remains an
  unallocated card repayment and never becomes an expense.
- [x] Transfer/bill edit, delete and restore recomputes allocations atomically and deterministically;
  users can correct an allocation explicitly.
- [x] Open, partially paid, paid, overdue and minimum-due progress are computed from dates and exact
  allocations rather than stored mutable status flags.
- [x] Accounts page shows upcoming/overdue bills and payment progress with no cross-currency total.
- [x] Write requests are idempotent; audit, user isolation, race/locking and rollback cases are
  covered by real-Postgres integration tests.
- [x] Contracts, API/web checks, browser tests and migration drift checks pass.

## Comments

Recording a bill is a liability reminder, not a ledger movement. Purchases already changed the card
amount owed; the payment transfer changes it again in the opposite direction.

The first implementation adds audited, idempotent bill creation and a user-scoped list. Amounts
use the card currency. The account row lock serializes overlapping submissions and changes to
the account kind.

The bill API projects payment progress from matching live transfers dated through today. A
repayment can cover bills issued by its transaction date. Automatic allocations use earliest due
date first. Explicit corrections reserve capacity before automatic allocations, and payments
within each group are ordered by transaction date and ID. Excess stays unallocated.

Bill edits, deletion and restoration use the card account lock. The Accounts page shows payment
progress and supports managing bills. The payment allocation API supports reviewing, replacing,
and resetting a correction for an individual transfer.
