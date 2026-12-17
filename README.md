# Proving Ground

An open-source playbook and Python CLI (`pg`). It lets a coding agent test, compare and safely
switch the STT and TTS vendors in a voice agent, in stages, on the team's own calls. Murf is
one candidate among several, with no special treatment in the tests.

Status: milestones M2 (setup checks and keys) and M3 (export, offline STT, noise and BVC) of
[docs/BUILD_PLAN.md](docs/BUILD_PLAN.md) are built and tested offline.

## What works today

| Command | Stage | What it does |
|---|---|---|
| `pg keys add <provider>` | 1 | Hidden prompt into the OS keychain; `--ref aws-sm://…`, `gcp-sm://`, `vault://`, `op://` for secrets managers; `--stdin` for CI |
| `pg keys check [--scope-test]` | 1 | `set` / `missing`, plus one cheap authenticated request per provider. Never a value |
| `pg keys remove <provider>` | 1 | Deletes from the keychain or forgets the reference |
| `pg setup inspect [path] --branch <deployed>` | 0 | Read-only stack map and audit findings for `PG_PLAN.md` |
| `pg setup check [path] [--baseline old.json]` | 1 | Every setup check on every incumbent and candidate; writes `pg-out/setup.json` and `pg-out/SetupCheck.html` |

| `pg export validate <dir>` | 2 | Checks `turns.jsonl` and the per-side WAVs the timing pull request writes |
| `pg refs build <export>` | 2 | Runs the internal reference pipeline (`--cmd` or `$PG_REFS_CMD`) with every tested vendor left out as teacher or judge |
| `pg refs check <export> --refs refs.jsonl` | 2 | Statuses, coverage, and no tested vendor among the teachers |
| `pg stt run <export> --refs refs.jsonl` | 2 | Streams each caller channel to every STT arm in the plan at recorded speed; writes `pg-out/stt.json` and `pg-out/OfflineSTT.html` |
| `pg stt run … --hints-ab --load-peak` | 2 | Adds S7 (entities with and without keyword hints) and S8 (parallel streams at the plan's peak) |
| `pg report stt` | 2 | Re-renders `OfflineSTT.html` from `pg-out/stt.json` |
| `pg bvc run <export> --refs refs.jsonl` | 3 | Noisiest calls through each filter (none, standalone filters in the plan, filters inside an STT), then each STT arm: N1 to N4; writes `BVC.html` |
| `pg tts mine <export>` | 4 | Mines terms (names, acronyms, amounts, dates, code-mixed words), adds the fixed number and date set and agent turns; writes `pg-out/tts/items.jsonl` |
| `pg tts calibrate --gold gold.jsonl --judge <model>` | 4 | The audio judge's precision and recall on a labelled gold set; counts are withheld below 80% / 60% |
| `pg tts run <export> --judge <model>` | 4 | Every TTS arm speaks every item at the phone line's rate and encoding; the judge (`--judge-cmd` or `$PG_JUDGE_CMD`, never a tested vendor) listens 3 times per clip; tokens replay at their logged pace for first audio and stop after interrupt (T1 to T5); writes `OfflineTTS.html` |
| `pg report tts` | 4 | Re-renders `OfflineTTS.html` from `pg-out/tts.json` |
| `pg sim mocks [path]` | 5 | Every tool (`register_function`, `@function_tool`) behind the `PG_MOCK_TOOLS` flag; exits 1 if one would reach a live system |
| `pg sim scenarios <export>` | 5 | Seeded scenario drafts matching the call mix; recorded caller turns cut through an 8 kHz line filter |
| `pg sim check <scenarios.yaml>` | 5 | Every scenario written and approved, clips present |
| `pg sim suite <scenarios.yaml> --copy A=bot.py --copy B=bot.py` | 5 | Pipecat Evals manifest and scenario files; refuses a simulator voice or judge from a tested vendor |
| `pg sim allow-hosts` | 5 | `PG_SIM_ALLOW` for the network guard, from the planned vendors' streaming endpoints |
| `pg sim compare --copy A=results --copy B=results` | 5 | M1 to M6 with the detectable gap; writes `Simulation.html`; exits 1 if a call reached a live system |
| `pg sim power --calls 180` | 5 | Smallest completion gap a run can detect (one-sided, 95%, 80% power) |
| `pg live shadow --shadow shadow.jsonl --scorecards scorecards.jsonl` | 6 | Gates to open the canary (vendor errors apart from client hang-ups, limit closes, live latency change, minimum volume); writes `Shadow.html`; exits 1 on a failed gate |
| `pg live canary --scorecards scorecards.jsonl --incumbent A --candidate B` | 7 | Canary against control on latency, completion, early hang-ups, vendor errors and the team's outcome; stage minimums; writes `Canary.html`; exits 1 with the revert step on a failed gate |
| `pg live latency --scorecards scorecards.jsonl` | 6, 7 | Per-component percentiles and error rates per stack; writes `Latency.html` |
| `pg live scorecard <call id> --scorecards scorecards.jsonl` | 6, 7 | One call's record as `Scorecard.html`, caller digits masked |
| `pg route check --config pg_routing.json` | 7 | Routes 10,000 synthetic call IDs through the hook; exits 1 if the share is more than 1 point off |

`pg setup check` exits 1 while any check fails, so CI can gate on it. `pg stt run` refuses
to start while Stage 1 still fails for an STT arm (`--accept-open-setup` overrides), refuses
vendors not in `proving-ground.toml`, and refuses references built by a tested vendor.

### Try Stage 2 without keys

A golden fixture replays scripted finals, so the whole stage runs offline:

```bash
G=tests/fixtures/stt/golden
uv run pg export validate $G/export
uv run pg stt run $G/export --refs $G/refs/refs.jsonl --path $G --replay $G/replay \
  --speed 0 --accept-open-setup --out pg-out
```

Live runs build each Pipecat service exactly as the plan describes it, with the key from
`pg keys`: `uv sync --extra pipecat` plus the vendor's Pipecat extra.

## How it is built

- `skill/checks/` and `limits/` hold every vendor fact: framework classes, parameters,
  models, formats, hosts, limits. The analyser in `evaluator/proving_ground/setup/` is
  generic and reads only these files. A test fails if a vendor name appears in code.
- The analyser reads code with `ast` and never runs it. It finds the entry point the worker
  runs (Dockerfile, Procfile or framework run call) and follows imports from there. It
  ignores look-alike, example and vendored folders, and never opens `.env` files.
- Candidates that are not yet in code are listed in `proving-ground.toml` (see
  `evaluator/proving_ground/setup/plan.py`) and get exactly the same checks.
- Stage 2 scoring (`evaluator/proving_ground/stt/`) normalises Devanagari, romanized and
  English text the same way, folds amounts (`₹1,25,000`, `1.25 lakh`, `ek lakh pachchis
  hazaar`) to one form, and matches jiwer's WER within 0.1 points. Masked reference words
  match anything. Time to final is measured on the audio clock from the export's speech end.
- Values marked `confirm: true` in the YAML have not been checked against the vendor's
  published page; M0 replaces those files with pinned copies.

## Development

```bash
uv sync
uv run pytest
uv run ruff check
```

The fixture repos in `tests/fixtures/repos/` hold a seeded Pipecat agent and a seeded LiveKit
agent, each with a clean twin. `tests/fixtures/expected/*.yaml` lists every seed;
`tests/test_fixture_repos.py` requires all of them found, nothing else, and no false "fixed".

`tests/e2e/bootstrap_harness.py` runs `prompt/BOOTSTRAP.md` through Stage 0 in headless Claude
Code against a seeded fixture (with a stale default branch) and scores the plan it writes.
