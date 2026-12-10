# 05: English, Hinglish and Gujarati chat

**What to build:** Make assistant language explicit, extend exact amount normalisation and localise
the chat path without translating user data or changing financial arithmetic.

Spec: `../spec.md` → Domain model and invariants → Language and voice; User stories →
Indian-language text and voice; Testing and release gates.

**Blocked by:** None

**Status:** implemented and verified for existing chat intents on `phase-6/t05-indian-language-chat`

- [x] Profile supports assistant language `english`, `hinglish` or `gujarati` separately from BCP-47
  formatting locale; Settings explains the distinction.
- [x] Gujarati digits normalise exactly; a documented bounded vocabulary covers tested lakh/crore,
  hundred/thousand and fractional forms in Latin, Devanagari and Gujarati scripts without guessing
  unsupported ambiguous phrases.
- [x] Date, currency, account, friend and merchant extraction preserves code-mixed proper names and
  cross-checks model amounts against deterministic normalisation.
- [x] Owned translations cover chat status, clarifications, confirmations, save/search/summary
  replies and errors; user data and server-produced amounts are never translated or recalculated.
- [x] The offline parser handles the supported high-precision language cases and remains the outage
  fallback; unsupported language asks a clarification rather than inventing an amount.
- [x] Prompt and typed schemas carry assistant language without allowing the model to change intent,
  amount, currency, account or server-produced financial values in prose.
- [ ] Unit/eval cases include code-mixed record/search/transfer/share/report/balance/bill/debt
  phrases, Gujarati digits, ambiguous forms and prompt-injection-shaped text.
- [ ] At least five live production-pipeline runs meet the spec's all-money/all-liability and 95%
  overall gates; provider errors and rules fallback are reported separately.
- [x] Full existing English evaluations remain above their release gate; API/web checks pass.

## Comments

The rest of the application chrome stays English in this phase. “Hinglish” is a product language
choice, not a fake locale code.

The exact parser accepts Gujarati and Devanagari digits and the existing English units, plus
`sau / सौ / સો`, `hazar / hazaar / हज़ार / हजार / હજાર`, `लाख / લાખ`, and
`karod / करोड़ / करोड / કરોડ`. With one supported unit it accepts `aadha / आधा / અડધો`
(0.5), `dedh / डेढ़ / ડેઢ / દોઢ` (1.5), and `dhai / ढाई / અઢી` (2.5).
It requests a digit amount when a supported ambiguity check detects a compound using
`sava`, `saadhe`, `paune` or a listed script equivalent. Bare `kal / कल / કાલે` asks
for a date in the offline transaction path.

The live runner accepts `--indian-languages` to exercise 30 synthetic inputs. It reports
raw provider accuracy, rules fallback counts, combined accuracy and exact-money accuracy.
Liability chat intents are tracked in Ticket 07. The Ticket 05 corpus exercises card
repayments through the existing transfer intent.

On 30 November 2026, five runs at concurrency four reached 150/150 combined and 95/95
exact-money cases, including the card repayment transfers. The raw provider scored
114/150 and 18 calls used the rules fallback. The wider bill and loan chat evaluation
remains part of Ticket 07.

The existing English live suite passed 59/60 cases and all eight report cases, above its
90% gate. The final focused chat integration run passed 77 tests after localizing account
and split questions, shared-expense receipts, and friend balances and settlements.
