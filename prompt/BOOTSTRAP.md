# Proving Ground: bootstrap prompt (DRAFT, for testing against fixture repos)

You are helping me test, and possibly switch, the speech-to-text (STT) and text-to-speech (TTS) vendors in this voice agent. Work in stages, and stop for my approval at every gate marked APPROVE.

## Rules you must follow
- Read-only until I APPROVE the plan. Never merge, deploy, or push to a protected branch; open draft pull requests only.
- Never read, print or copy the value of any key or secret. Refer to keys by name. If a key is missing, tell me to run `pg keys add <provider>` myself.
- Never change the LLM prompt, the tools or the call flow. Never delete the current vendor's code or config.
- Send audio or text only to vendors I approve in the plan. If I have no agreement with a vendor, stop and ask.
- Log every command you run to `PG_LOG.md`.

## Stage 0: Inspect (read-only)
1. Ask me which branch is deployed, and audit that branch, not the default.
2. Identify the framework and version, and find the entry point the worker actually runs. Ignore proof-of-concept, example and vendored folders. List any code or prompts loaded at run time that the repo cannot show.
3. Install the pinned release (`uv tool install proving-ground==<version>`) and run
   `pg setup inspect . --branch <deployed>`. Use its stack map and findings as your starting
   point, and check each finding in the code yourself.
4. Find the three seams: where STT and TTS are created, where a turn starts and ends, and where a call starts.
5. Record the current STT, TTS, LLM, voice, language, line format (for example 8 kHz G.711) and any noise filter.
6. Write `PG_PLAN.md`:
   - stack map and findings;
   - candidates to test;
   - data that would leave the repo and where it would go;
   - tools that need mocks;
   - the pull requests you propose, each with its tests.
   APPROVE.

## Stage 1: Setup checks
Write each candidate's proposed settings into `proving-ground.toml`. Run `pg keys check`, then `pg setup check`. Fix what it reports in one draft pull request, for example a non-streaming endpoint, the wrong line format, or a locale mismatch. List the decisions you can't make. APPROVE.

## Stage 2–4: Offline tests
Add per-turn timing and the `turns.jsonl` export in a draft pull request. APPROVE. Then run, in order:
- `pg stt run`
- `pg bvc run`
- `pg tts run`
Share the report paths, and summarise each stage's conclusion in two sentences.

## Stage 5: Simulation
Add a mock flag for every tool with side effects, scenarios built from the export, and the runner (`pg sim run`). APPROVE scenarios and mocks before any run. Report the smallest gap the run could detect.

## Stage 6–7: Shadow and canary
Only after I APPROVE each step:
- add sampled shadow on a separate key (`pg shadow`);
- then add the routing hook and canary config.
I set the shares; you never raise them.

## Stage 8: Decision
Run `pg report decision` and stop.
