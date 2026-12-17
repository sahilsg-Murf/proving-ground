# Proving Ground: build and test plan

Status: draft for the agents and API teams. Source: PR/FAQ v4 and the report mocks (sample data).
Scope: release 1 (Pipecat and LiveKit in Python). Work is grouped into milestones with exit tests. There are no calendar dates: each milestone ends when its exit test passes.

## 1. What release 1 ships

1. **Setup checks** for every candidate, split by STT and TTS, run first. They confirm streaming endpoints, line format, model, locale and script, connection reuse, region and concurrency headroom.
2. **Key handling**: a `pg keys` CLI. Keys go to the OS keychain or an existing secrets manager. The coding agent sees only whether a key is set and whether a test call passed.
3. **Offline STT**: word error rate and related tests on the customer's caller audio, scored against machine-built references.
4. **Noise and BVC**: noise filters compared on the noisiest calls (Murf BVC, Krisp BVC, none).
5. **Offline TTS**: an audio LLM judge hears each clip with the text it was given and flags any TTS error (mispronunciation, number reading, skipped or added words, wrong language or script, glitch). Latency percentiles. No human listening, and no naturalness or preference scoring.
6. **Simulation** through Pipecat Evals and LiveKit Agent Simulations, with mocks, scenarios from call exports and a sample-size statement.
7. **Shadow, sampled**: TTS on Pipecat, on a separate key.
8. **Canary**: a routing hook and a config switch.
9. **Reports**: one view per stage, a latency-and-errors view (P10, P50, P90, P99 per component and end to end), call scorecards and a stack review. No commercial figures in any report.

Release 2 adds automatic return, LiveKit and STT shadow, and voice match.

## 2. Repository layout

```
proving-ground/
  prompt/BOOTSTRAP.md            # the two-page prompt a human reads and pastes
  skill/SKILL.md                 # skill pack entry for Claude Code and Cursor
  skill/recipes/{pipecat,livekit}/   # seam recipes: timing, adapter, mocks, shadow, routing
  skill/checks/{tts,stt}/<vendor>.yaml # setup checks, one file per vendor, generated from limits pages
  evaluator/                     # Python package `proving-ground` (CLI: pg)
    keys/                        # keyring + secrets-manager backends; never prints values
    export/                      # turns.jsonl + per-side WAV contract and validators
    refs/                        # reference-transcript pipeline (teachers, judge, clean, synthetic)
    stt/  tts/  bvc/             # offline test runners
    sim/                         # scenario builder, runner adapters, power calculator
    live/                        # scorecard schema, shadow and canary readers
    report/                      # static HTML reports matching the mocks
  limits/                        # pinned copies of vendor limits and close codes
  tests/                         # unit, contract, golden, end-to-end
```

## 3. Design decisions to keep

- **Keys never enter the repo or the agent's context.**
  - `pg keys add <provider>` reads from a hidden prompt into the OS keychain (`keyring`), or registers a reference to AWS Secrets Manager, GCP Secret Manager, Vault or 1Password (`op://`).
  - The runtime resolves keys only inside the evaluator process.
  - `pg keys check` prints `set`, `missing` and `scope test passed` only.
  - Secret scanning runs on every pull request the agent opens.
- **References for word error rate come from machines, never from a person and never from Claude transcribing audio.** Reuse the internal pipeline:
  - teacher passes;
  - an audio judge scoring each source;
  - keep, fix, mask or drop;
  - punctuation carry-over;
  - synthetic clips whose label is the input text. Claude may write the sentences.
  - **Rule:** a model that is a candidate in the run cannot be a teacher or judge in that run. When Finch is a candidate, Bodhan and Core are excluded, so teachers come from outside the candidate set (for example Azure MAI-Transcribe and Gemini).
- **TTS errors come from one audio LLM judge.** It receives the clip and its input text and returns: error yes/no, error type, and the words affected. It is checked once against a gold set Murf maintains, and the report shows its precision and recall.
- **Neutral by construction.** Every candidate gets the same checks, data and tests. Murf-specific depth is limited to richer limits data in `limits/`.
- **Streaming everywhere.** A candidate tested over REST or batch endpoints fails the setup check before any test runs.
- **Reports carry no prices or costs.**

## 4. Milestones and exit tests

### M0: Prerequisites (API and agents teams)
- Ship a supported Falcon TTS service and a Finch STT service for Pipecat.
- Publish a Falcon and Finch limits and close-codes page, and pin it into `limits/`.
- Separate client hang-ups (499, broken pipe) from vendor errors in Murf's own error metric.
- Create the shadow tenant: key, quota, kill switch and tag.
- Decide per-region concurrency for trial plans.
- **Exit:** the services pass Pipecat's TTS and STT contract tests, and the limits page is versioned.

### M1: Gate experiments (agents team; needs vendor keys and approval to send scripts out)
| Experiment | Pass | Otherwise |
|---|---|---|
| Audio LLM judge on 50 terms (20 names, 15 amounts and dates, 15 code-mixed) per vendor; gold labels from Murf linguists, once | Precision ≥ 80%, recall ≥ 60% | Try another judge model or prompt; otherwise ship TTS reports without error counts |
| Simulation variance: Pipecat Evals, two vendors, 5 repeated runs of 60 scenarios | Run-to-run spread in task completion ≤ 3 points | Raise default calls per copy, or report ranges only |
| Synthetic vs recorded callers on the same scenarios | Same STT ranking in both | Raise the recorded-audio share above 30% |
| Reference pipeline on 500 customer-like clips | Judge agreement with gold ≥ 95% | Add a third teacher |

### M2: Setup checks and keys
- `pg keys` with keychain and secrets-manager backends.
- Check YAML for Murf, ElevenLabs, Cartesia, Sarvam, Deepgram and Krisp; a static analyser finds the endpoint, model, format and tokenizer in Pipecat and LiveKit code.
- **Tests:** unit tests per check; a fixture repo per framework with every misconfiguration seeded; the analyser must find 100% of seeded faults with no false "fixed".
- **Exit:** run on `murf-voice-agent` (production branch). It finds the stale-branch trap, the look-alike folders, the S3-loaded code and the mislabelled voice metric.

### M3: Export and offline STT and BVC
- `turns.jsonl` export with absolute timestamps, vendor and voice per turn (the timing PR).
- STT runner over streaming endpoints at recorded speed; S1 to S9; BVC runner (S7 and false interruptions through VAD).
- Reference pipeline wrapper around the internal scripts.
- **Tests:** golden audio set with known transcripts; WER computed to within 0.1 points of the reference implementation; normalisation tests for Devanagari, romanized and lakh-format amounts.
- **Exit:** report produced on 3 design partners in under 24 hours.

### M4: Offline TTS
- Term miner, telephony render over streaming endpoints, audio LLM judge with a fixed prompt and output schema, latency replay.
- **Tests:** judge calibration reproduced from M1; schema validation on every judge response; the same clip judged 3 times agrees at least 95% of the time; latency replay at logged token pace.
- **Exit:** judge precision holds at or above the M1 figure on partner data.

### M5: Simulation
- Mock flag for tools (it replaces commented-out imports); scenario builder from exports; Pipecat Evals and LiveKit runners; Coval and Cekura recipes; power calculator; caller-audio injection and an 8 kHz line filter.
- **Tests:** a mock-coverage test fails if any simulated call reaches a live system; seeded runs are reproducible; the power calculator matches a closed-form check.
- **Exit:** 5 partners run simulation; the report states its detectable gap.

### M6: Shadow, canary and live views
- Sampled TTS shadow on Pipecat: bounded queue, fire-and-forget, backoff on 429, 1008 and 4029.
- Routing hook (80 to 150 lines), config switch, scorecard writer, latency-and-errors view.
- **Tests:**
  - load test at 2× partner peak with shadow on; live P90 change ≤ 10 ms;
  - routing share within 1 point over 10,000 call IDs;
  - every call keeps one vendor;
  - revert takes effect within 60 seconds;
  - client hang-ups never counted as vendor errors.
- **Exit:** shadow on 3 partners with no live-latency change; 2 partners at a 25% canary.

### M7: Launch
- Signed, hash-pinned release on GitHub and PyPI; docs page, `llms.txt` entry and docs-MCP answer for the bootstrap prompt; skill-directory listings.
- **Exit:** a fresh engineer completes stages 1 to 4 on a sample Pipecat agent from the docs alone.

## 5. Test pyramid

| Layer | What | Where it runs |
|---|---|---|
| Unit | Checks, WER normalisation, judge schema, power calculator, key backends | CI, every commit |
| Contract | Vendor adapters: streaming, format, flush, interruption, close codes | CI nightly with sandbox keys |
| Fixture repos | Seeded misconfigurations per framework; agent must find and fix them | CI nightly; Claude Code runs the prompt headless |
| Golden data | Audio and text with known answers for STT, TTS, BVC | CI nightly |
| Dogfood | Full run on `murf-voice-agent` as design partner zero | Each milestone |
| Partners | 5 design partners, stages 1 to 7 | M3 onward |

## 6. Working in Claude Code

- Put this file and the PR/FAQ in the new repo. Add a `CLAUDE.md` with:
  - the rules in section 3;
  - "never read key values; never transcribe audio";
  - the test commands.
- Start with M2's fixture repos and the `pg keys` CLI: both are self-contained and test the agent's reliability first.
- Run the bootstrap prompt against the fixture repos in headless Claude Code in CI. That makes the prompt itself testable.
