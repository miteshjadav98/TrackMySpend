# Voice release evaluation

Print the versioned scripts with `uv run python -m tests.evals.run_voice --scripts`.
Use fabricated financial data. For each script, collect clean and moderately noisy
WebM/Opus, Ogg/Opus or MP4/AAC clips from at least three distinct speakers who consent
to Google Speech recognition and Gemini processing for this evaluation. Pair each
speaker's clean and moderate clips. Label speakers with pseudonymous IDs.

Keep the recordings and their manifest in an access-controlled fixture directory.
Each fixture entry names a file relative to the manifest and records consent. An individual
entry looks like this.

```json
{
  "version": "voice-fixtures-001",
  "cases": "voice-v1",
  "synthetic_financial_data": true,
  "fixtures": [
    {
      "case": "en-transfer",
      "speaker": "speaker-01",
      "condition": "clean",
      "audio": "en-transfer-speaker-01-clean.webm",
      "consented": true
    }
  ]
}
```

Set up FFmpeg, Application Default Credentials and a test project with Speech-to-Text V2
and Vertex AI enabled. The evaluation uses the voice model and location from the API
settings and the configured Gemini understanding model. Pass `--env-file` to select a
test configuration.

```bash
uv run python -m tests.evals.run_voice --manifest /path/to/manifest.json --output /path/to/result.json
```

Run the same command with `--auto-detect` and a separate output path to assess the default
recording mode. This run requires the detected language and exact financial fields to match.
Both modes score the transcript as a fresh chat turn using the default English profile.

Every fixture must recover the expected intent, type, exact amount, currency and account
names through transcription and chat understanding. The report records the case, speaker
ID, noise condition, speech provider, model, region, latency and failure stage. It contains
only measurements and fixture IDs. Leave `VOICE_ENABLED=false` until the gate passes.
