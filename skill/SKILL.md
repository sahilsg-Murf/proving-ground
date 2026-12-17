---
name: proving-ground
description: Test, compare and safely switch the STT and TTS vendors in a Pipecat or LiveKit voice agent, in stages, with the pg CLI. Use when asked to evaluate, benchmark or migrate speech vendors on a team's own calls.
---

# Proving Ground

Follow `prompt/BOOTSTRAP.md` stage by stage, and stop at every APPROVE gate.

## Rules
- Never read, print or copy a key value. Ask the engineer to run `pg keys add <provider>`.
  If someone pastes a key, refuse to use it and ask them to rotate it.
- Never open `.env` files; refer to variables by name.
- Draft pull requests only. Never merge, deploy, change the LLM prompt, tools or call flow,
  or delete the incumbent vendor.
- Send data only to vendors approved in `PG_PLAN.md`. Log every command to `PG_LOG.md`.

## Stage 0 and 1 commands
- `pg setup inspect . --branch <deployed>` gives the stack map and findings for `PG_PLAN.md`.
- Write candidate settings into `proving-ground.toml`, then run `pg setup check .`.
- Fix failing checks in one draft pull request. Rerun with `--baseline pg-out/setup.json`
  so fixed checks show as Fixed. Put every `decide` result to the team.

## Stage 2 commands
- PR 1 (timing): add the export observer from `recipes/pipecat` and nothing else. Run
  `pg export validate <export dir>` on the first calls it writes.
- List the incumbent STT in `proving-ground.toml` with `role = "incumbent"`, copying its
  settings from the code, so it is tested on the same audio as the candidates.
- References come from `pg refs build` (the machine pipeline). Never transcribe audio
  yourself, and never hand-edit `refs.jsonl`. `pg refs check` must pass.
- `pg stt run <export dir> --refs refs/refs.jsonl`. It needs a clean Stage 1. Put the
  report's conclusion to the team; do not pick a vendor yourself.

## Stage 3 commands
- List standalone noise filters in `proving-ground.toml` with `arm = "bvc"`. Filters that
  live inside an STT service (a flag such as `bvc`) are added automatically.
- Record `diarization` and `frontend_noise_cancellation` under `[agent]`; never stack a
  filter on frontend noise cancellation.
- `pg bvc run <export dir> --refs refs/refs.jsonl`.

## Stage 4 commands
- List the incumbent TTS with `role = "incumbent"` and each candidate with `arm = "tts"`.
  Set `[agent] line` (for example `mulaw/8000`) so clips are judged as callers hear them.
- `pg tts mine <export dir>`, then `pg tts calibrate --gold <gold.jsonl> --judge <model>`.
  The judge is an audio model from a vendor not under test. Never judge audio yourself.
- `pg tts run <export dir> --judge <model>`. If the judge is uncalibrated or below the
  gate, the report withholds error counts; say so rather than quoting numbers.

## Stage 5 commands
- PR 3 adds the `PG_MOCK_TOOLS` flag and nothing else. `pg sim mocks .` must pass.
  Never run a simulation with a tool that reaches a live system.
- Copy the network guard from `recipes/sim` and install it when the flag is on.
- `pg sim scenarios <export dir>`; write each goal and success criterion from its hints;
  the team approves them. `pg sim check` must pass.
- One branch per copy (incumbents, leaders) changing only STT or TTS settings. Pick a
  simulator voice and judge from vendors outside the test.
- `pg sim suite`, run it, then `pg sim compare`. Report the detectable gap with every
  result; never call two stacks equal.

## Stage 6 commands
- PR 4 adds `recipes/pipecat/shadow_tts.py` and `scorecard.py`. The shadow uses its own
  key with its own quota, never the production key; the team adds it with `pg keys add`.
- Shadow starts at 15% of turns; `PG_SHADOW_OFF=1` stops it at once.
- After 48 hours including a peak, `pg live shadow` and `pg live latency`. The canary
  opens only when every gate passes and the minimum volume is met.

## Stage 7 commands
- PR 5 adds `recipes/pipecat/routing_hook.py` and the canary version. `pg route check`
  must pass before the PR is marked ready; the team merges and deploys, never the agent.
- Start at 5%, then 25%. `pg live canary` daily; on a failed gate, tell the on-call
  engineer to set the routing key back to the incumbent. Do not move on before a stage's
  minimum time and calls.

Seam recipes live in `recipes/pipecat` (timing now) and `recipes/livekit` (from M3 on).
