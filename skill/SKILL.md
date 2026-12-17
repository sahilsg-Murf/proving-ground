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

Seam recipes for later stages live in `recipes/pipecat` and `recipes/livekit` (M3 onward).
