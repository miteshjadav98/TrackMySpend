# 08: Phase 6 documentation, verification and review

**What to build:** Reconcile the delivered balance/liability/language/voice behavior into public
docs, measure the high-risk paths and review the complete phase before owner acceptance.

Spec: `../spec.md` (all sections).

**Blocked by:** 01, 02, 03, 04, 05, 06, 07

**Status:** local verification complete; hosted CI, consented voice accuracy evaluation and owner acceptance pending

- [x] README roadmap and usage explain anchors, known vs unknown balances, bills, debt plans,
  supported chat languages, voice review and the no-audio-retention promise.
- [x] Architecture documents cash effects, payment allocation, language/transcription boundaries,
  provider failure, privacy metadata, scale triggers and configuration.
- [x] GLOSSARY and ADR 0003 match shipped names and invariants; any implementation departure is
  resolved in code/docs rather than left contradictory.
- [x] `docs/phase-6-report.md` records delivered scope, migrations, full commands/results, known
  limits, live text/voice evaluations, privacy verification and next steps.
- [x] `docs/PROGRESS.md` records branch/merge/publish state exactly and a reproducible local owner
  acceptance flow.
- [x] A 100,000-movement account benchmark measures current balance and paginated history; bill
  allocation race tests and speech latency/cost-limit results are recorded.
- [ ] Full Python/web checks, all tests, contracts, migration drift, production build, both
  container builds and hosted CI pass; opt-in/provider skips are named, not reported as green.
- [x] A senior review of `phase-6/integration` finds correctness, security/privacy, performance,
  contract, architecture and test gaps; blocking findings are fixed in this ticket.
- [x] Local desktop/mobile, light/dark, keyboard and microphone acceptance is ready for the owner;
  the branch is not merged to main until accepted.

## Comments

The final report must distinguish transcript accuracy from end-to-end financial-field accuracy.
Word error rate alone is not a release criterion.

Local verification evidence is in `docs/phase-6-report.md`. The review found two
P2 issues, loan repayment cycle overlap and missing PUT in CORS preflight. Both
are corrected with regressions in this ticket. The 100,000-movement benchmark
passed the one-second p95 gate and all 16 bill allocation/lifecycle tests passed.
The combined hosted-CI release checkbox remains open until the branch is published
and CI runs. The consented voice corpus and owner acceptance are still pending.
