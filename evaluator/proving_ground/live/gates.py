"""Gates to open the canary (shadow) and to move the canary on (Appendix F). Every limit
is a default the team can edit in the plan's [gates] table."""

from __future__ import annotations

import math
from collections import defaultdict
from statistics import NormalDist

from ..stt.metrics import percentile
from .records import stack

DEFAULTS = {
    "shadow_error_points": 0.5, "shadow_live_latency_ms": 10.0, "shadow_min_turns": 5000,
    "shadow_min_hours": 48.0, "canary_latency_ms": 50.0, "canary_completion_points": 1.0,
    "canary_error_points": 0.5, "outcome_detect_points": 2.0,
    "stages": {"canary-5": {"hours": 72, "calls": 1000},
               "canary-25": {"hours": 168, "calls": 5000}},
}
LIMIT_CODES = {429, 1008, 4029}
COMPONENTS = ("stt", "llm", "tts")


def _rate(num: float, den: float) -> float | None:
    return num / den if den else None


def _v2v(cards: list[dict]) -> list[float]:
    return [t["v2v_ms"] for c in cards for t in c["turn_timings"] if t.get("v2v_ms") is not None]


# --- shadow --------------------------------------------------------------------------------

def shadow_summary(shadow: list[dict], live: list[dict], gates: dict | None = None,
                   key_limit: int | None = None) -> dict:
    g = {**DEFAULTS, **(gates or {})}
    out = {"arms": {}, "rows": []}
    live_turns = sum(c["turns"] for c in live)
    out["sampled"] = len(shadow)
    out["live_turns"] = live_turns
    out["share"] = _rate(len(shadow), live_turns)
    stamps = [r["at"] for r in shadow]
    out["hours"] = (max(stamps) - min(stamps)) / 3600 if stamps else 0.0
    out["peak_inflight"] = max((r.get("inflight") or 0 for r in shadow), default=0)
    out["key_limit"] = key_limit
    closes = [r for r in shadow if r.get("close_code") in LIMIT_CODES]
    out["limit_closes"] = len(closes)
    out["vendors"] = sorted({r["vendor"] for r in shadow})
    rows = []
    for arm in ("tts", "stt"):
        sh = [r for r in shadow if r["arm"] == arm]
        live_err = sum(c["vendor_errors"].get(arm, 0) for c in live)
        a = _rate(live_err, live_turns)
        if not sh:
            rows.append({"gate": f"{arm.upper()} vendor errors, excluding client hang-ups",
                         "a": a, "b": None, "limit": f"≤ +{g['shadow_error_points']} pts",
                         "result": "Not shadowed", "unit": "pct"})
            continue
        b = _rate(sum(r.get("error_kind") == "vendor" for r in sh), len(sh))
        ok = a is not None and b is not None and b <= a + g["shadow_error_points"] / 100
        rows.append({"gate": f"{arm.upper()} vendor errors, excluding client hang-ups",
                     "a": a, "b": b, "limit": f"≤ +{g['shadow_error_points']:g} pts",
                     "result": "Pass" if ok else "Fail", "unit": "pct"})
    rows.append({"gate": "Client hang-ups (499, broken pipe)",
                 "a": _rate(sum(c["client_hangup"] for c in live), len(live)),
                 "b": _rate(sum(r.get("error_kind") == "client_hangup" for r in shadow),
                            len(shadow)),
                 "limit": "Counted apart", "result": "Info", "unit": "pct"})
    rows.append({"gate": "Connection-limit closes (1008, 4029, 429)", "a": None,
                 "b": len(closes), "limit": "0", "result": "Pass" if not closes else "Fail",
                 "unit": "count"})
    on = [t["v2v_ms"] for c in live for t in c["turn_timings"]
          if t.get("shadow") and t.get("v2v_ms") is not None]
    off = [t["v2v_ms"] for c in live for t in c["turn_timings"]
           if not t.get("shadow") and t.get("v2v_ms") is not None]
    effect = (percentile(on, 90) - percentile(off, 90)) if on and off else None
    rows.append({"gate": "Live latency change caused by shadow", "a": None, "b": effect,
                 "limit": f"≤ +{g['shadow_live_latency_ms']:g} ms",
                 "result": "No data" if effect is None else
                 "Pass" if effect <= g["shadow_live_latency_ms"] else "Fail", "unit": "ms"})
    out["rows"] = rows
    out["live_effect_ms"] = effect
    enough = len(shadow) >= g["shadow_min_turns"] and out["hours"] >= g["shadow_min_hours"]
    out["enough"] = enough
    out["minimum"] = {"turns": g["shadow_min_turns"], "hours": g["shadow_min_hours"]}
    failed = [r["gate"] for r in rows if r["result"] == "Fail"]
    out["failed"] = failed
    out["open_canary"] = enough and not failed
    return out


# --- canary --------------------------------------------------------------------------------

def _z_rise(p_ctrl: float, n_ctrl: int, p_can: float, n_can: int) -> bool:
    """A rise only when the canary's rate is significantly higher (one-sided, 95%)."""
    if not n_ctrl or not n_can:
        return False
    pool = (p_ctrl * n_ctrl + p_can * n_can) / (n_ctrl + n_can)
    se = math.sqrt(pool * (1 - pool) * (1 / n_ctrl + 1 / n_can))
    return se > 0 and (p_can - p_ctrl) / se > NormalDist().inv_cdf(0.95)


def _measures(control: list[dict], canary: list[dict], g: dict, outcome: str | None) -> list:
    rows = []
    a, b = percentile(_v2v(control), 90), percentile(_v2v(canary), 90)
    rows.append({"measure": "Voice-to-voice latency, P90", "a": a, "b": b, "unit": "ms",
                 "gate": f"within +{g['canary_latency_ms']:g} ms",
                 "result": "No data" if a is None or b is None else
                 "Pass" if b <= a + g["canary_latency_ms"] else "Fail"})
    done = lambda cs: _rate(sum(bool(c.get("completed")) for c in cs),  # noqa: E731
                            sum(c.get("completed") is not None for c in cs))
    a, b = done(control), done(canary)
    rows.append({"measure": "Call completion", "a": a, "b": b, "unit": "pct",
                 "gate": f"within −{g['canary_completion_points']:g} pt",
                 "result": "No data" if a is None or b is None else
                 "Pass" if b >= a - g["canary_completion_points"] / 100 else "Fail"})
    early = lambda cs: _rate(sum(c["client_hangup"] and c.get("duration_s", 99) < 10  # noqa: E731
                                 for c in cs), len(cs))
    a, b = early(control), early(canary)
    rise = a is not None and b is not None and _z_rise(a, len(control), b, len(canary))
    rows.append({"measure": "Early hang-ups (first 10 s)", "a": a, "b": b, "unit": "pct",
                 "gate": "no rise", "result": "No data" if a is None or b is None else
                 "Fail" if rise else "Pass"})
    err = lambda cs: _rate(sum(sum(c["vendor_errors"].values()) for c in cs),  # noqa: E731
                           sum(c["turns"] for c in cs))
    a, b = err(control), err(canary)
    rows.append({"measure": "Vendor errors, excluding hang-ups", "a": a, "b": b, "unit": "pct",
                 "gate": f"≤ +{g['canary_error_points']:g} pts",
                 "result": "No data" if a is None or b is None else
                 "Pass" if b <= a + g["canary_error_points"] / 100 else "Fail"})
    rep = lambda cs: (sum(c.get("repeats", 0) for c in cs) / len(cs)) if cs else None  # noqa: E731
    rows.append({"measure": "Repeats (“sorry?”) per call", "a": rep(control), "b": rep(canary),
                 "unit": "num", "gate": "info", "result": "Info"})
    if outcome:
        rate = lambda cs: _rate(sum(c.get("outcome") == outcome for c in cs), len(cs))  # noqa: E731
        a, b = rate(control), rate(canary)
        from ..sim.power import detectable_gap
        p = a if a is not None else 0.5
        detect = detectable_gap(min(len(control), len(canary)), p) if canary else None
        rows.append({"measure": f"{outcome.replace('_', '-').capitalize()} rate", "a": a,
                     "b": b, "unit": "pct", "gate": "info",
                     "result": "Too early" if detect is None or
                     detect * 100 > g["outcome_detect_points"] else "Info"})
    return rows


def canary_summary(cards: list[dict], route_key: str, incumbent: str, candidate: str,
                   gates: dict | None = None, outcome: str | None = None) -> dict:
    g = {**DEFAULTS, **(gates or {})}
    live = [c for c in cards if (c.get("route") or {}).get("key") == route_key]
    canary = [c for c in live if c["route"].get("vendor") == candidate]
    control = [c for c in live if c["route"].get("vendor") == incumbent]
    rows = _measures(control, canary, g, outcome)
    stages = []
    by_stage: dict[str, list] = defaultdict(list)
    for c in sorted(live, key=lambda c: c["_start"]):
        by_stage[c["stage"]].append(c)
    for name, cs in by_stage.items():
        can = [c for c in cs if c["route"]["vendor"] == candidate]
        ctl = [c for c in cs if c["route"]["vendor"] == incumbent]
        res = [r for r in _measures(ctl, can, g, None) if r["result"] == "Fail"]
        span = (cs[-1]["_start"] - cs[0]["_start"]) / 3600 if cs else 0
        need = g["stages"].get(name, {})
        stages.append({"stage": name, "canary": len(can), "control": len(ctl),
                       "hours": span, "need": need,
                       "gates": "All pass" if not res else
                       "Fails: " + ", ".join(r["measure"] for r in res)})
    failed = [r["measure"] for r in rows if r["result"] == "Fail"]
    current = stages[-1] if stages else None
    ready = bool(current and current["need"] and current["canary"] >= current["need"]["calls"]
                 and current["hours"] >= current["need"]["hours"])
    return {"rows": rows, "stages": stages, "failed": failed, "canary_calls": len(canary),
            "control_calls": len(control), "route_key": route_key, "incumbent": incumbent,
            "candidate": candidate, "current": current, "stage_ready": ready,
            "versions": sorted({c.get("agent_version") for c in canary
                                if c.get("agent_version")})}


# --- latency and errors -----------------------------------------------------------------------

LAT_COMPONENTS = [("endpoint_ms", "Endpointing (end of speech detected)"),
                  ("bvc_ms", "Background voice cancellation"),
                  ("stt_final_ms", "STT time to final"),
                  ("llm_first_token_ms", "LLM time to first token"),
                  ("tts_first_audio_ms", "TTS time to first audio"),
                  ("transport_ms", "Transport and playout"),
                  ("v2v_ms", "Voice-to-voice, end to end")]


def latency_summary(cards: list[dict], labels: dict[str, str] | None = None) -> dict:
    groups: dict[str, list] = defaultdict(list)
    for c in cards:
        groups[stack(c)].append(c)
    stacks = []
    for key, cs in groups.items():
        turns = [t for c in cs for t in c["turn_timings"]]
        comps = []
        for field, label in LAT_COMPONENTS:
            xs = [t[field] for t in turns if t.get(field) is not None]
            if xs:
                comps.append({"field": field, "label": label,
                              **{f"p{p}": percentile(xs, p) for p in (10, 50, 90, 99)}})
        nturns = sum(c["turns"] for c in cs)
        errors = {k: _rate(sum(c["vendor_errors"].get(k, 0) for c in cs), nturns)
                  for k in COMPONENTS}
        stacks.append({"key": key, "label": (labels or {}).get(key, key), "calls": len(cs),
                       "turns": nturns, "components": comps, "errors": errors,
                       "limit_closes": sum(len(c.get("close_codes") or []) for c in cs),
                       "failed_turns": _rate(sum(c.get("failed_turns", 0) for c in cs), nturns),
                       "client_hangups": _rate(sum(c["client_hangup"] for c in cs), len(cs))})
    return {"stacks": sorted(stacks, key=lambda s: -s["calls"])}
