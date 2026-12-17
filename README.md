# Proving Ground

An open-source playbook and Python CLI (`pg`). It lets a coding agent test, compare and safely
switch the STT and TTS vendors in a voice agent, in stages, on the team's own calls. Murf is
one candidate among several, with no special treatment in the tests.

Status: **milestone M2** (setup checks and keys) of [docs/BUILD_PLAN.md](docs/BUILD_PLAN.md).

## What works today

| Command | Stage | What it does |
|---|---|---|
| `pg keys add <provider>` | 1 | Hidden prompt into the OS keychain; `--ref aws-sm://…`, `gcp-sm://`, `vault://`, `op://` for secrets managers; `--stdin` for CI |
| `pg keys check [--scope-test]` | 1 | `set` / `missing`, plus one cheap authenticated request per provider. Never a value |
| `pg keys remove <provider>` | 1 | Deletes from the keychain or forgets the reference |
| `pg setup inspect [path] --branch <deployed>` | 0 | Read-only stack map and audit findings for `PG_PLAN.md` |
| `pg setup check [path] [--baseline old.json]` | 1 | Every setup check on every incumbent and candidate; writes `pg-out/setup.json` and `pg-out/SetupCheck.html` |

`pg setup check` exits 1 while any check fails, so CI can gate on it.

## How it is built

- `skill/checks/` and `limits/` hold every vendor fact: framework classes, parameters,
  models, formats, hosts, limits. The analyser in `evaluator/proving_ground/setup/` is
  generic and reads only these files. A test fails if a vendor name appears in code.
- The analyser reads code with `ast` and never runs it. It finds the entry point the worker
  runs (Dockerfile, Procfile or framework run call) and follows imports from there. It
  ignores look-alike, example and vendored folders, and never opens `.env` files.
- Candidates that are not yet in code are listed in `proving-ground.toml` (see
  `evaluator/proving_ground/setup/plan.py`) and get exactly the same checks.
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
