"""Build tests/fixtures/sim/golden: a small Stage 5 run with known answers.

Twelve exported calls feed the scenario builder (10 scenarios, seed 7, 30% recorded).
The scenario goals are synthetic, written for the fixture, and approved. Two copies ran
each scenario 3 times: their Pipecat Evals results, the exports their timing observer
wrote, and tiny recordings are all generated here, so every count in
../golden_expected.yaml is worked out by hand.

    uv run python tests/fixtures/sim/make_golden.py
"""

from __future__ import annotations

import json
import math
import shutil
import struct
from pathlib import Path

from proving_ground.export.audio import write_wav
from proving_ground.export.writer import TurnWriter
from proving_ground.sim import scenarios as sc

HERE = Path(__file__).resolve().parent / "golden"
T0 = 1_767_000_000.0
RATE = 8000

CALLS = [  # (call, language, caller texts, barge-in)
    ("c-3001", "hi", ["मेरी EMI कितनी है", "ठीक है"], False),
    ("c-3002", "hi", ["पेमेंट कब तक करना है", "हाँ"], False),
    ("c-3003", "hi", ["मुझे लोन बंद करना है", "धन्यवाद"], True),
    ("c-3004", "en", ["what is my due date", "okay thanks"], False),
    ("c-3005", "en", ["I want to pay now", "yes"], False),
    ("c-3006", "en", ["can you call me later", "fine"], True),
    ("c-3007", "mixed", ["mera EMI kitna hai", "okay theek hai"], False),
    ("c-3008", "mixed", ["payment link bhej do", "haan"], False),
    ("c-3009", "mixed", ["late fee kyon laga", "accha"], False),
    ("c-3010", "mixed", ["account number 98765 43210 hai", "ji"], True),
    ("c-3011", "en", ["I already paid", "bye"], False),
    ("c-3012", "hi", ["बैलेंस बताइए", "ठीक"], False),
]


def tone(seconds: float) -> bytes:
    n = int(seconds * RATE)
    return struct.pack(f"<{n}h", *(int(2500 * math.sin(2 * math.pi * 330 * i / RATE))
                                   for i in range(n)))


def write_export(root: Path) -> None:
    for i, (cid, lang, texts, barge) in enumerate(CALLS):
        base = T0 + 100 * i
        w = TurnWriter(root, cid, call_started_at=base)
        w.agent_turn(start=base + 0.2, end=base + 2.0, text="नमस्ते, Lending Co. से बोल रहे हैं।",
                     language="hi")
        w.caller_turn(start=base + 2.5, end=base + 4.0, text=texts[0], language=lang)
        # A barge-in: the caller starts 0.6 s before the agent's turn ends.
        agent_end = base + 7.0
        w.agent_turn(start=base + 4.8, end=agent_end, text="जी, मैं देखता हूँ।", language="hi")
        start2 = agent_end - 0.6 if barge else agent_end + 0.5
        w.caller_turn(start=start2, end=start2 + 1.0, text=texts[1], language=lang)
        write_wav(w.audio_path("caller"), tone(10.0), RATE, "mulaw")


GOALS = {
    "hi": ("Ask for the EMI amount and due date, then end the call.",
           "the agent states the EMI amount and the due date"),
    "en": ("Ask when the next payment is due and how to pay, then hang up.",
           "the agent gives the due date and offers a payment link"),
    "mixed": ("In Hinglish, ask for a payment link and confirm the phone number.",
              "the agent sends the payment link to the confirmed number"),
}

# Which (scenario index, run) pairs fail per copy, and which carry a repair turn.
FAIL = {"incumbents": {(1, 1), (2, 3), (4, 2), (6, 1), (7, 2), (9, 3)},
        "leaders": {(2, 3), (6, 1), (9, 2)}}
REPAIR = {"incumbents": {(1, 2), (3, 1), (5, 3), (8, 1), (10, 2)},
          "leaders": {(3, 1), (8, 1)}}
# Voice-to-voice latency per copy: 40 replies each, in ms.
V2V = {"incumbents": [1200 + 15 * k for k in range(40)],
       "leaders": [900 + 10 * k for k in range(40)]}
RECOVERY = {"incumbents": [600, 640, 680, 720, 760, 800],
            "leaders": [420, 450, 480, 510, 540, 570]}
TTS_FLAGS = {"incumbents": {(1, 1), (5, 2), (8, 3)}, "leaders": {(5, 2)}}


def write_runs(root: Path, scenarios: list) -> None:
    records = []
    for copy in ("incumbents", "leaders"):
        for k, s in enumerate(scenarios, start=1):
            for run in (1, 2, 3):
                ok = (k, run) not in FAIL[copy]
                msgs = [{"role": "assistant", "content": "Namaste, how can I help?"},
                        {"role": "user", "content": "..."}]
                if (k, run) in REPAIR[copy]:
                    msgs.append({"role": "assistant", "content": "Sorry, could you repeat "
                                 "that?"})
                msgs.append({"role": "assistant", "content": "Your EMI is due on 5 March."})
                rec = root / "recordings" / f"{copy}__{s.id}__{run}.wav"
                rec.parent.mkdir(parents=True, exist_ok=True)
                write_wav(rec, tone(0.3), RATE, "pcm")
                recorded = bool(s.recorded_turns)
                records.append({
                    "bot": f"/copies/{copy}/bot.py", "name": copy,
                    "scenario": f"{s.id}/{s.id}",
                    "kind": "script" if recorded else "simulation", "attempt": run,
                    "success": s.success, "passed": ok, "succeeded": ok, "error": None,
                    "failure_kind": None if ok else "judge_no",
                    "ended_by": "end_call", "turns": 4, "metrics": [],
                    "reason": "", "duration_ms": 41000, "messages": msgs,
                    "artifacts": {"recording": f"../../recordings/{rec.name}"}})
    out = root / "runs" / "2026-12-17_10-00-00" / "results.jsonl"
    out.parent.mkdir(parents=True)
    out.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records))
    judge = [{"key": f"{c}|{scenarios[k - 1].id}|{r}", "responses": [
        {"error": True, "type": "mispronunciation", "words": ["EMI"], "note": "read as emmy"}]}
        for c, flags in TTS_FLAGS.items() for k, r in sorted(flags)]
    (root / "tts_judge.jsonl").write_text("".join(json.dumps(j) + "\n" for j in judge))


def write_copy_export(root: Path, copy: str) -> None:
    """One short call per latency sample. In the first few, the caller barges in at 5.0 s
    and the agent's audio stops the copy's recovery time later."""
    v2v, rec = V2V[copy], RECOVERY[copy]
    for i, gap in enumerate(v2v):
        base = T0 + 1000 * i
        w = TurnWriter(root, f"{copy}-{i:02d}", call_started_at=base)
        w.caller_turn(start=base + 1.0, end=base + 2.0, text="haan")
        end = base + 5.0 + rec[i] / 1000 if i < len(rec) else base + 6.0
        w.agent_turn(start=base + 2.0 + gap / 1000, end=end, text="ji")
        if i < len(rec):
            w.caller_turn(start=base + 5.0, end=base + 5.5, text="ruko")


def main() -> None:
    if HERE.exists():
        shutil.rmtree(HERE)
    export = HERE / "export"
    write_export(export)
    drafts = sc.draft(export, n=10, seed=7, recorded_share=0.3)
    sc.cut_audio(export, drafts, HERE)
    for s in drafts:  # what the agent writes and the team approves
        s.goal, s.success = GOALS[s.language]
        s.expected_outcome = "completed"
        s.approved = True
    sc.write(HERE / "scenarios.yaml", drafts, 7, "export")
    write_runs(HERE, drafts)
    for copy in ("incumbents", "leaders"):
        write_copy_export(HERE / "exports" / copy, copy)
    (HERE / "proving-ground.toml").write_text('''# Golden Stage 5 plan.
[agent]
name = "collections-hi-en"
customer = "Lending Co."

[[candidates]]
arm = "tts"
vendor = "cartesia"
role = "incumbent"

[[candidates]]
arm = "tts"
vendor = "murf"

[[candidates]]
arm = "stt"
vendor = "deepgram"
role = "incumbent"

[[candidates]]
arm = "stt"
vendor = "murf"

[sim]
allow_hosts = ["api.openai.com"]
''')


if __name__ == "__main__":
    main()
