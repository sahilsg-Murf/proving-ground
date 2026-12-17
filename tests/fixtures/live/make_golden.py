"""Build tests/fixtures/live/golden: Stage 6 and 7 records with known answers.

Every scorecard is written by the scorecard recipe the agent repo copies
(skill/recipes/pipecat/scorecard.py), so the fixture also pins the recipe's format.
Every count in ../golden_expected.yaml is worked out by hand from the rules below.

    uv run python tests/fixtures/live/make_golden.py
"""

from __future__ import annotations

import importlib.util
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent / "golden"
T0 = 1_767_000_000.0
H = 3600.0

_spec = importlib.util.spec_from_file_location(
    "pg_scorecard", ROOT / "skill/recipes/pipecat/scorecard.py")
scorecard = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(scorecard)

INC_TTS = {"vendor": "elevenlabs", "model": "eleven_flash_v2_5", "voice": "Priya"}
LEAD_TTS = {"vendor": "murf", "model": "falcon", "voice": "Shaan"}
STT = {"vendor": "deepgram", "model": "nova-3"}
ROUTE = "pg_tts"
VERSION = "collections-v42"


class Close(Exception):
    def __init__(self, code):
        super().__init__(f"closed {code}")
        self.code = code


def _turn(card, start, stt_ms, llm_ms, tts_ms, *, bvc=None, shadow=False, text=None):
    caller_end = start + 3.0
    stt = caller_end + stt_ms / 1000
    llm = stt + llm_ms / 1000
    card.turn(start=start, caller_end=caller_end, stt_final=stt, llm_first_token=llm,
              tts_first_audio=llm + tts_ms / 1000, caller_text=text, endpoint_ms=300,
              bvc_ms=bvc, transport_ms=50, shadow=shadow)


def shadow_stage(out: Path) -> None:
    """40 live calls x 10 turns over 50 hours; 60 turns (15%) shadowed to the leader."""
    rows = []
    for k in range(40):
        start = T0 + k * (50 * H / 39)
        card = scorecard.Scorecard(f"s-{4001 + k}", "shadow", started_at=start,
                                   agent_version=VERSION)
        card.services(tts=INC_TTS, stt=STT)
        sampled = {0, 1} if k < 20 else {0}
        for i in range(10):
            on = i in sampled
            # The live path pays 4 ms on a shadowed turn: 1200 ms becomes 1204 ms.
            _turn(card, start + i * 10, 250, 400, 554 if on else 550, shadow=on)
            if on:
                n = len(rows)
                rows.append({"call_id": card.call_id, "turn": i, "vendor": "murf", "arm": "tts",
                             "at": start + i * 10, "queued_ms": 1.0, "inflight": n % 8 + 1,
                             "first_audio_ms": 110.0,
                             "error_kind": "client_hangup" if n in (10, 40) else None,
                             "close_code": None, "backoff_s": 0.0})
        if k in (3, 13, 23, 33):
            card.error("tts", Close(1011))
        if k == 5:
            card.error("tts", BrokenPipeError())
        if k == 25:
            card.error("tts", 499)
        card.finish(str(out / "scorecards.jsonl"), completed=True, ended_at=start + 120)
    with (out / "shadow.jsonl").open("w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r) + "\n")


def canary_stage(out: Path, name: str, n: int, every: int, start: float, span_h: float,
                 control_bad: dict, canary_bad: dict) -> None:
    ctl = can = 0
    for i in range(n):
        t = start + i * (span_h * H / (n - 1))
        on = i % every == 0
        j = can if on else ctl
        bad = canary_bad if on else control_bad
        vendor = "murf" if on else "elevenlabs"
        cid = f"{name.replace('canary-', 'c')}-{5000 + i}"
        card = scorecard.Scorecard(cid, name, route={"key": ROUTE, "vendor": vendor},
                                   started_at=t, agent_version=VERSION)
        card.services(tts=LEAD_TTS if on else INC_TTS, stt=STT)
        texts = bad.get("texts", {}).get(j, [None] * 4)
        for k in range(4):
            if on:
                _turn(card, t + k * 8, 200, 400, 110, bvc=40, text=texts[k])
            else:
                _turn(card, t + k * 8, 250, 400, 250, text=texts[k])
            for ev in bad.get("events", {}).get((j, k), []):
                card.event(ev)
        for _ in range(bad["errors"].get(j, 0)):
            card.error("tts", Close(1011))
        early = j in bad["early"]
        if early:
            card.error("tts", BrokenPipeError())
        card.finish(str(out / "scorecards.jsonl"), completed=j not in bad["incomplete"],
                    outcome="promise_to_pay" if j % 3 == 0 else "callback",
                    repeats=1 if j % bad["repeat_every"] == 0 else 0,
                    ended_at=t + (6 if early else 40))
        if on:
            can += 1
        else:
            ctl += 1


def main() -> None:
    if HERE.exists():
        shutil.rmtree(HERE)
    HERE.mkdir(parents=True)
    shadow_stage(HERE)
    # canary-5: 200 calls over 80 h, every 20th on the leader (10 canary, 190 control).
    canary_stage(HERE, "canary-5", 200, 20, T0 + 60 * H, 80,
                 control_bad={"incomplete": set(range(0, 170, 10)),  # 17
                              "early": {1, 31, 61, 91, 121, 151},  # 6
                              "errors": {2: 1, 52: 1, 102: 1}, "repeat_every": 5},
                 canary_bad={"incomplete": set(), "early": set(), "errors": {},
                             "repeat_every": 99})
    # canary-25: 100 calls over 10 h, every 4th on the leader (25 canary, 75 control).
    canary_stage(HERE, "canary-25", 100, 4, T0 + 150 * H, 10,
                 control_bad={"incomplete": set(range(0, 72, 8)),  # 9
                              "early": {3, 33},
                              "errors": {4: 1, 44: 1}, "repeat_every": 5},
                 canary_bad={"incomplete": {5, 10, 15}, "early": {7}, "errors": {9: 1},
                             "repeat_every": 10,
                             "texts": {0: ["my account is 98765 43210", "yes",
                                           "can I pay on the 5th", "okay"]},
                             "events": {(0, 2): ["Barge-in, stop 84 ms"]}})
    (HERE / "routing.json").write_text(json.dumps(
        {"key": ROUTE, "incumbent": "elevenlabs", "candidate": "murf", "share": 0.25,
         "salt": VERSION}, indent=2) + "\n")
    (HERE / "proving-ground.toml").write_text(
        '[agent]\nname = "Collections agent"\ncustomer = "Fixture Finance"\n\n'
        "[gates]\nshadow_min_turns = 50\n")


if __name__ == "__main__":
    main()
