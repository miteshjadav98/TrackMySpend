# 06: Push-to-talk transcription

**What to build:** Add bounded, private, editable speech transcription to the chat composer through
a provider-neutral backend and Google Cloud Speech-to-Text V2 implementation.

Spec: `../spec.md` → Language and voice; API and contract → Voice; Architecture; Scale, failure and
operations plan.

**Blocked by:** 05

**Status:** implemented on `phase-6/t06-push-to-talk`; live accuracy gate pending

- [x] `SpeechTranscriber` has a fake test provider and configurable Google Cloud STT V2 provider
  using ADC; startup/config validation does not affect deployments with voice disabled.
- [x] The authenticated multipart endpoint accepts only probed/allowlisted audio, verifies content,
  enforces 45 seconds and 8 MB, rate/cost limits requests and returns an editable transcript plus
  bounded metadata.
- [x] Explicit English, Hindi/Hinglish and Gujarati selection maps to validated maintained provider
  language/model/region combinations; no preview automatic detection is a release dependency.
- [x] Raw audio and transcript text are absent from logs, metrics, database, object storage and
  error reporting; temporary bytes are discarded on success, failure and cancellation.
- [x] The web requests microphone permission only after a press, probes recording MIME support and
  supports record, stop, cancel, re-record, transcribing and retry states.
- [x] A successful transcript populates the ordinary composer and is never auto-sent; the user can
  edit or discard it before the existing chat path sees it.
- [x] Permission denial, unsupported browser, over-limit input, timeout/quota/provider failure and
  offline mode leave typed chat usable and show actionable, translated feedback.
- [x] API tests use fake audio/provider responses; browser tests cover permission and state flows on
  mobile/desktop, keyboard and screen-reader names. No test calls the paid provider by default.
- [ ] A consented synthetic fixture evaluation meets the spec's exact finance-field gate and records
  provider/model/region, latency and failures without real financial data.
- [x] Local API/web/build/container checks pass, including enabled and disabled voice cases.

## Comments

Re-check provider language support and limits when implementation begins. The planning references
were current on 25 November 2026; these are external contracts, not timeless assumptions.

The API uses Chirp 3 with explicit `en-IN`, `hi-IN` or `gu-IN` in `eu` or `us`.
The voice recorder is disabled by default. On the integration branch, the mic button
sits beside Send and the composer shows live frequency bars from the recording stream.
The [release evaluation](../../../tests/evals/voice.md) scores exact finance fields and
reports latency and failures using pseudonymous fixture IDs. Speech-to-Text is enabled
in the development project. A synthetic English clip verified the live transcription
path. The consented clean and moderate-noise fixtures and full accuracy gate are pending.

Local verification passed 855 API tests, 42 browser tests, contract and migration
checks, and both container builds. The API image passed startup and upload smoke
tests with voice enabled and disabled using a fake provider.
