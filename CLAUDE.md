# Proving Ground

Proving Ground is an open-source playbook and Python CLI (`pg`). It lets a coding agent test, compare and safely switch the STT and TTS vendors in a customer's voice agent. It works in stages:

1. setup checks
2. offline STT
3. noise and BVC
4. offline TTS
5. simulation
6. shadow
7. canary
8. decision

Murf is one candidate among several, with no special treatment in the tests.

## Sources of truth, in order
1. `docs/BUILD_PLAN.md`: scope, milestones, exit tests. Wins on any conflict.
2. `docs/report-mocks/`: what each report shows. Open `index.html` in a browser.
3. `docs/PRFAQ_Proving_Ground_v5.md`: product intent, reasoning, test battery (Appendix C), corner cases (Appendix M) and milestones (Appendix T). Consistent with the two above.

## Hard rules
- Never read, print, log or commit a key value. Keys enter through `pg keys add` into the OS keychain or a secrets manager. Code and agents see only `set` / `missing` / `scope test passed`.
- Never transcribe audio with Claude. Reference transcripts come from the machine pipeline: teacher models, then an audio judge, then keep, fix, mask or drop, plus synthetic clips with known text. Claude may write synthetic sentences.
- A model that is a candidate in a run is never a teacher or judge in that run.
- Every candidate gets the same checks, data and tests. Vendor-specific facts live only in `limits/` and `skill/checks/`.
- Candidates are tested over streaming endpoints only. A REST or batch setup fails the setup check.
- Reports show no prices, costs or commercial terms.
- In customer repos, the agent opens draft pull requests only. It never merges, deploys, changes the LLM prompt, tools or call flow, or deletes the incumbent vendor.
- Simulated calls never reach a live system: every tool with side effects is mocked, and a test fails if one escapes.
- Client hang-ups (499, broken pipe) are counted apart from vendor errors.

## Start here
Milestone M2 in `docs/BUILD_PLAN.md`:
1. Scaffold the repo layout in BUILD_PLAN section 2: Python 3.11+, `uv`, `pytest`, `ruff`.
2. Build `pg keys` (`add`, `check`, `remove`) with a `keyring` backend and an AWS Secrets Manager reference backend. Add tests proving values never reach stdout, logs or exceptions.
3. Build two fixture repos, one Pipecat and one LiveKit agent in Python, with every setup misconfiguration seeded. Write the setup-check analyser until it finds all of them.
4. Run `prompt/BOOTSTRAP.draft.md` against the fixture repos in headless Claude Code and record what it gets wrong.

## Commands
- `uv run pytest` (unit, fixture-repo, git-trap and report tests)
- `uv run ruff check`
- `uv run pg setup check tests/fixtures/repos/pipecat_seeded --no-keys` to see the analyser at work
- `uv run pg stt run tests/fixtures/stt/golden/export --refs tests/fixtures/stt/golden/refs/refs.jsonl --path tests/fixtures/stt/golden --replay tests/fixtures/stt/golden/replay --speed 0 --accept-open-setup` runs Stage 2 offline on the golden fixture
- `uv run python tests/fixtures/stt/make_golden.py` rebuilds that fixture; `tests/fixtures/stt/golden_expected.yaml` holds the hand-worked numbers
- `uv run pg bvc run tests/fixtures/bvc/golden/export --refs tests/fixtures/bvc/golden/refs/refs.jsonl --path tests/fixtures/bvc/golden --replay tests/fixtures/bvc/golden/replay --speed 0 --share 0.4 --accept-open-setup` runs Stage 3 offline
- `G=tests/fixtures/tts/golden; uv run pg tts calibrate --gold $G/gold/gold.jsonl --judge google:gemini --judge-replay $G/gold/judge.jsonl --out pg-out/tts/calibration.json && uv run pg tts run $G/export --items $G/items.jsonl --path $G --judge google:gemini --judge-replay $G/judge.jsonl --replay $G/replay --speed 0 --accept-open-setup` runs Stage 4 offline (`tests/fixtures/tts/make_golden.py` rebuilds it; `golden_expected.yaml` holds the hand-worked numbers)
- `G=tests/fixtures/sim/golden; uv run pg sim mocks tests/fixtures/repos/pipecat_clean --out pg-out/sim/mocks.json && uv run pg sim compare --path $G --scenarios $G/scenarios.yaml --copy incumbents=$G/runs --copy leaders=$G/runs --export incumbents=$G/exports/incumbents --export leaders=$G/exports/leaders --mocks pg-out/sim/mocks.json --sample` runs the Stage 5 comparison (`tests/fixtures/sim/make_golden.py` rebuilds it)
- `G=tests/fixtures/live/golden; uv run pg live shadow --shadow $G/shadow.jsonl --scorecards $G/scorecards.jsonl --key-limit 200 --path $G && uv run pg live canary --scorecards $G/scorecards.jsonl --incumbent elevenlabs --candidate murf --outcome promise_to_pay --path $G && uv run pg route check --config $G/routing.json` runs the Stage 6 and 7 views (`tests/fixtures/live/make_golden.py` rebuilds it)
- `uv run python tests/e2e/bootstrap_harness.py pipecat_seeded livekit_seeded` runs the bootstrap prompt headless (needs `claude`; costs credit)

## Definition of done for any change
- Unit tests pass (`uv run pytest`); `uv run ruff check` is clean.
- Any new report field appears in the matching mock, or the mock is updated in the same change.
- A new check carries a fixture that fails without it.
