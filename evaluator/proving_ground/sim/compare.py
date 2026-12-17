"""Compare two copies of the agent (incumbents against leaders) on M1 to M6.

Task completion is compared at the smallest gap the run can detect (``power``); P90
latency, barge-in recovery and repair turns at a 95% bootstrap interval on the difference,
seeded so the same results give the same report. A difference inside its interval is
"No gap detected", never "equal".
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field

from ..stt.metrics import percentile
from .power import detectable_gap, table
from .results import CallResult

TOO_FEW = 0.10  # a completion gap wider than this cannot say anything about hard callers


@dataclass
class Copy:
    name: str
    stack: str
    results: list[CallResult]
    timing: dict = field(default_factory=dict)
    escapes: list[dict] = field(default_factory=list)
    tts_errors: int | None = None


def _rate(rs: list[CallResult]) -> tuple[float | None, int]:
    judged = [r for r in rs if r.completed is not None]
    return (sum(r.completed for r in judged) / len(judged) if judged else None), len(judged)


def _boot(a: list[float], b: list[float], stat, rng: random.Random, n: int = 1000):
    if len(a) < 2 or len(b) < 2:
        return None
    diffs = []
    for _ in range(n):
        ra = [a[rng.randrange(len(a))] for _ in a]
        rb = [b[rng.randrange(len(b))] for _ in b]
        diffs.append(stat(rb) - stat(ra))
    lo, hi = percentile(diffs, 2.5), percentile(diffs, 97.5)
    return (hi - lo) / 2


def _p90(xs):
    return percentile(xs, 90)


def _mean(xs):
    return sum(xs) / len(xs) if xs else None


def _completion_row(name, a, b, label_few=False):
    (pa, na), (pb, nb) = _rate(a), _rate(b)
    if pa is None or pb is None:
        return {"measure": name, "a": pa, "b": pb, "diff": None, "detect": None,
                "unit": "pts", "result": "No data"}
    pooled = (pa * na + pb * nb) / (na + nb)
    detect = detectable_gap(min(na, nb), pooled)
    diff = pb - pa
    if label_few and detect > TOO_FEW:
        result = "Too few calls"
    elif diff < -detect:
        result = "Worse"
    elif diff > detect:
        result = "Better"
    else:
        result = "No gap detected"
    return {"measure": name, "a": pa, "b": pb, "diff": diff, "detect": detect, "unit": "pts",
            "result": result, "n": [na, nb]}


def _stat_row(name, a, b, stat, unit, rng, lower_good=("Faster", "Slower")):
    va, vb = stat(a) if a else None, stat(b) if b else None
    hw = _boot(a, b, stat, rng)
    if va is None or vb is None or hw is None:
        return {"measure": name, "a": va, "b": vb, "diff": None, "detect": hw, "unit": unit,
                "result": "No data"}
    diff = vb - va
    result = lower_good[0] if diff < -hw else lower_good[1] if diff > hw else "No gap detected"
    return {"measure": name, "a": va, "b": vb, "diff": diff, "detect": hw, "unit": unit,
            "result": result}


def compare(copies: list[Copy], scenarios: list, mocks: list, *, runner: str,
            voice_vendor: str, seed: int = 7, context: dict | None = None) -> dict:
    if len(copies) != 2:
        raise ValueError("simulation compares exactly two copies: incumbents and leaders")
    rng = random.Random(seed)  # noqa: S311 - seeded for reproducible reports
    a, b = copies
    hard = {s.id for s in scenarios if s.hard}
    recorded = [s for s in scenarios if s.recorded_turns]
    rows = [
        _completion_row("Task completion", a.results, b.results),
        _stat_row("Voice-to-voice latency, P90", a.timing.get("v2v_ms", []),
                  b.timing.get("v2v_ms", []), _p90, "ms", rng),
        _stat_row("Recovery after barge-in, P90", a.timing.get("barge_in_recovery_ms", []),
                  b.timing.get("barge_in_recovery_ms", []), _p90, "ms", rng),
        _stat_row("Repair turns per call", [r.repair_turns for r in a.results if not r.broken],
                  [r.repair_turns for r in b.results if not r.broken], _mean, "per call", rng,
                  ("Fewer", "More")),
        {"measure": "TTS errors flagged by the judge", "a": a.tts_errors, "b": b.tts_errors,
         "diff": (b.tts_errors - a.tts_errors) if a.tts_errors is not None
         and b.tts_errors is not None else None, "detect": None, "unit": "count",
         "result": "Info"},
        _completion_row("Hard callers, completion",
                        [r for r in a.results if r.scenario in hard],
                        [r for r in b.results if r.scenario in hard], label_few=True),
    ]
    broken = sum(r.broken for c in copies for r in c.results)
    escapes = sum(len(c.escapes) for c in copies)
    mocked = sum(t.mocked for t in mocks)
    n = min(len(a.results), len(b.results))
    pooled = _rate(a.results + b.results)[0]
    worse = [r["measure"] for r in rows if r["result"] in ("Worse", "Slower", "More")]
    safe = broken == 0 and escapes == 0 and mocked == len(mocks) and not worse
    return {
        "stage": "simulation", "context": context or {},
        "runner": runner, "voice_vendor": voice_vendor, "seed": seed,
        "copies": [{"name": c.name, "stack": c.stack, "calls": len(c.results),
                    "broken": sum(r.broken for r in c.results), "escapes": c.escapes}
                   for c in copies],
        "scenarios": len(scenarios),
        "runs": round(n / len(scenarios)) if scenarios else None,
        "calls_per_copy": n,
        "broken_flows": broken,
        "broken_detail": [{"copy": r.copy, "scenario": r.scenario, "run": r.run,
                           "ended_by": r.ended_by, "error": r.error}
                          for c in copies for r in c.results if r.broken],
        "escapes": escapes,
        "mocks": {"mocked": mocked, "total": len(mocks),
                  "unmocked": [t.to_json() for t in mocks if not t.mocked]},
        "caller_audio": {"recorded_share": len(recorded) / len(scenarios) if scenarios
                         else 0.0, "line_filter": True},
        "completion_rate": pooled,
        "detectable_gap": rows[0]["detect"],
        "rows": rows,
        "bigger_runs": table(pooled if pooled is not None else 0.9),
        "worse": worse,
        "safe_for_shadow": safe,
    }
