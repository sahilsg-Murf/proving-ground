# Simulation recipes (Stage 5)

Two copies of the agent (incumbents and leaders) talk to the same synthetic and recorded
callers. Nothing in a simulated call may reach a live system.

## 1. Mock flag (PR 3, its own pull request)

Every tool with side effects picks its mock when `PG_MOCK_TOOLS=1`, by an `if` on the flag,
never by commenting an import in or out:

```python
import os
if os.getenv("PG_MOCK_TOOLS") == "1":
    from tools.mock import collect_payment, send_sms
else:
    from tools.live import collect_payment, send_sms
```

`pg sim mocks <repo>` lists every tool (`register_function`, `@function_tool`) and exits 1
while any is not switched. A tool with no side effects (a clock, a lookup in a bundled
table) may be listed under `[sim] pure_tools` in `proving-ground.toml` for the team to
approve. Mocks return recorded responses; seed test identities for one-time passwords and
identity checks, never customer accounts.

## 2. Network guard

Copy `sim_guard.py` into the agent and install it at start when the flag is on. It blocks
and logs any connection to a host outside `PG_SIM_ALLOW` (`pg sim allow-hosts` prints the
streaming endpoints of every planned vendor plus `[sim] allow_hosts`, such as the LLM).
`pg sim compare --escapes NAME=escapes.jsonl` fails the run on a single escape.

## 3. Callers

`pg sim scenarios <export>` drafts seeded scenarios that match the call mix and cuts
recorded caller turns (default 30% of scenarios) through the 8 kHz line filter. Write each
scenario's `goal`, `success` and `expected_outcome` from its hints; the team approves it
(`approved: true`). `pg sim check` must pass.

The simulator voice must come from a vendor outside the test. `sim_voice.py` line-filters
it; put it on the harness's import path.

## 4. Runners

### Pipecat Evals (default)

```bash
pg sim suite pg-out/sim/scenarios.yaml --copy incumbents=../copy-a/bot.py \
  --copy leaders=../copy-b/bot.py --voice kokoro:hf_alpha
cd pg-out/sim/pipecat
PG_MOCK_TOOLS=1 PG_SIM_ALLOW=$(pg sim allow-hosts) PG_SIM_ESCAPES=escapes.jsonl \
  uv run pipecat eval suite manifest.yaml
```

Each copy runs with the timing observer from `recipes/pipecat` writing its own export
(`PG_EXPORT_DIR`), which gives voice-to-voice latency and barge-in recovery.

### LiveKit Agent Simulations, Coval, Cekura

Run the scenarios on the platform as its documentation describes, with the same mock flag,
guard and simulator-voice rule. Then write one line per call in the common format and pass
the file to `pg sim compare --copy NAME=calls.jsonl`:

```json
{"copy": "leaders", "scenario": "s-001", "run": 1, "completed": true,
 "ended_by": "end_call", "error": null,
 "messages": [{"role": "assistant", "content": "..."}], "recording": "calls/s-001-1.wav"}
```

`completed` is the platform's goal verdict (`null` when the call broke before one).
`ended_by` is `end_call`, `bot`, `max_turns`, `max_duration`, `silence` or `error`; the last
three count as broken flows. Map the platform's own export fields onto these; check them
against its current documentation, since exports change between releases.

## 5. Compare

```bash
pg sim compare --scenarios pg-out/sim/scenarios.yaml \
  --copy incumbents=pg-out/sim/pipecat/runs --copy leaders=pg-out/sim/pipecat/runs \
  --export incumbents=../copy-a/pg-export --export leaders=../copy-b/pg-export \
  --escapes leaders=pg-out/sim/pipecat/escapes.jsonl --mocks pg-out/sim/mocks.json
```

The report states the smallest task-completion gap the run could detect. A 180-call run
catches broken flows and gaps of about 8 points; it never proves two stacks equal.
