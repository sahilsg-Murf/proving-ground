"""Stage 5 report: Simulation.html, matching docs/report-mocks/Simulation.html."""

from __future__ import annotations

from .layout import conclusion, e, page, section, table
from .stt import num

_CHIP = {"Faster": "ok", "Better": "ok", "Fewer": "ok", "No gap detected": "ok",
         "Worse": "bad", "Slower": "bad", "More": "bad"}


def _pts(v, sign=False) -> str:
    if v is None:
        return "—"
    s = f"{v * 100:+.1f}" if sign else f"{v * 100:.1f}"
    return s.replace("-", "−") + (" pts" if sign else "%")


def _val(v, unit, sign=False) -> str:
    if v is None:
        return "—"
    if unit == "pts":
        return _pts(v, sign)
    if unit == "ms":
        return (f"{v:+,.0f}" if sign else f"{v:,.0f}").replace("-", "−") + " ms"
    if unit == "count":
        return f"{v:+d}".replace("-", "−") if sign else f"{v:,d}"
    return (f"{v:+.2f}" if sign else f"{v:.2f}").replace("-", "−")


def _detect(r) -> str:
    d = r["detect"]
    if d is None:
        return "—"
    if r["unit"] == "pts":
        return f"±{d * 100:.1f} pts"
    if r["unit"] == "ms":
        return f"±{d:,.0f} ms"
    return f"±{d:.2f}"


def _tile(label: str, value: str, note: str) -> str:
    return ('<div style="background: #FFFFFF; border: 1px solid #E3E5EA; border-radius: 12px; '
            'padding: 16px"><div style="font-size: 12px; color: #4B5563; font-weight: 500">'
            f'{e(label)}</div><div style="font-size: 24px; font-weight: 700; margin-top: 6px; '
            f'color: #111827">{e(value)}</div><div style="font-size: 12.5px; color: #4B5563; '
            f'margin-top: 4px">{e(note)}</div></div>')


def _gap(v) -> str:
    return "—" if v is None else f"~{v * 100:.0f} pts"


def build_conclusion(s: dict) -> str:
    a, b = (c["name"] for c in s["copies"])
    parts = []
    if s["escapes"]:
        parts.append(f"{s['escapes']} simulated call(s) reached a live system; the run is "
                     "void until the tool that made them is mocked.")
    if s["mocks"]["mocked"] < s["mocks"]["total"]:
        parts.append(f"{s['mocks']['total'] - s['mocks']['mocked']} tool(s) are not behind "
                     "the mock flag.")
    flows = ("No broken flows" if not s["broken_flows"] else
             f"{s['broken_flows']} broken flow(s)")
    gap = s["detectable_gap"]
    rows = {r["measure"]: r for r in s["rows"]}
    if s["worse"]:
        parts.append(f"{flows}. {b.capitalize()} are worse on: {', '.join(s['worse'])}.")
    else:
        parts.append(f"{flows} and no gap larger than this run can detect (about "
                     f"{gap * 100:.0f} points of task completion)." if gap is not None else
                     f"{flows}.")
    good = []
    for m, word in (("Voice-to-voice latency, P90", "faster at P90"),
                    ("Repair turns per call", "needs fewer repair turns")):
        if rows[m]["result"] in ("Faster", "Fewer"):
            good.append(word)
    if good:
        parts.append(f"The {b}' stack is {' and '.join(good)}.".replace("is needs", "needs"))
    if s["safe_for_shadow"]:
        tail = "Safe to move to shadow"
        if gap is not None and gap > 0.02:
            tail += "; this run does not prove the stacks equal within 2 points"
        parts.append(tail + ".")
    else:
        parts.append("Do not move to shadow yet.")
    del a
    return " ".join(parts)


def render_simulation(s: dict, available: set[str] | None = None) -> str:
    a, b = s["copies"]
    n = s["calls_per_copy"]
    tiles = ('<section aria-label="Key results" style="display: grid; grid-template-columns: '
             'repeat(auto-fit, minmax(220px, 1fr)); gap: 12px">'
             + _tile("Broken flows", str(s["broken_flows"]),
                     f"Across {a['calls'] + b['calls']:,} calls")
             + _tile("Smallest detectable gap", _gap(s["detectable_gap"]),
                     f"Task completion, {n:,} calls")
             + _tile("Tools mocked", f"{s['mocks']['mocked']} of {s['mocks']['total']}",
                     "No call reached a live system" if not s["escapes"] else
                     f"{s['escapes']} call(s) reached a live system")
             + _tile("Caller audio", f"{s['caller_audio']['recorded_share'] * 100:.0f}% "
                     "recorded", "Rest synthetic; 8 kHz line filter")
             + "</section>")
    rows = []
    for r in s["rows"]:
        chip = f'<span class="chip {_CHIP.get(r["result"], "neu")}">{e(r["result"])}</span>'
        rows.append([e(r["measure"]), num(_val(r["a"], r["unit"])), num(_val(r["b"], r["unit"])),
                     num(_val(r["diff"], r["unit"], sign=True)), num(_detect(r)), chip])
    cmp_ = section(f"Incumbent stack against {b['name']}' stack".replace("leaders'", "leaders'"),
                   table([("Measure", "26%"), (a["name"].capitalize(), "14%"),
                          (b["name"].capitalize(), "14%"), ("Difference", "13%"),
                          (f"Detectable at {n:,} calls", "15%"), ("Result", "18%")], rows),
                   f"Simulator voice from a vendor outside the test ({s['voice_vendor']}). "
                   f"Runner: {s['runner']}.")
    sizes = list(s["bigger_runs"])
    if n not in {x["calls"] for x in sizes}:
        sizes = [{"calls": n, "gap": s["detectable_gap"], "use": "This run"}] + sizes
    bigger = section("What a bigger run could detect", table(
        [("Calls per copy", "25%"), ("Smallest gap", "25%"), ("Use", "50%")],
        [[e(f"{x['calls']:,}" + (" (this run)" if x["calls"] == n else "")),
          num(_gap(x["gap"])), e(x["use"])] for x in sizes]),
        f"At the task completion this run saw ({_pts(s['completion_rate'])}), one-sided at "
        "95% confidence and 80% power. Judge variance widens every figure.")
    extra = ""
    if s["broken_detail"] or s["mocks"]["unmocked"]:
        rows = [[e(x["copy"]), e(x["scenario"]), num(str(x["run"])), e(x["ended_by"]),
                 e(x["error"] or "")] for x in s["broken_detail"][:30]]
        rows += [[e("—"), e(t["name"]), num("—"), e("not mocked"), e(f"{t['file']}:{t['line']} "
                                                                     f"{t['how']}")]
                 for t in s["mocks"]["unmocked"]]
        extra = section("What broke", table([("Copy", "16%"), ("Scenario", "16%"), ("Run", "8%"),
                                             ("Ended by", "16%"), ("Detail", "44%")], rows))
    ctx = s.get("context", {})
    lede = (f"Two copies of the agent: {a['name']} ({a['stack']}) and {b['name']} "
            f"({b['stack']}). {s['scenarios']} scenarios from the team's call mix, "
            f"{s['runs']} runs each, {n:,} synthetic calls per copy, tools mocked.")
    return page(title="Stage 5 simulation", current="Simulation.html",
                h1="Stage 5 · Simulation: the whole agent on the chosen stack", lede=lede,
                context=" · ".join(e(x) for x in (ctx.get("customer"), ctx.get("agent")) if x),
                body=conclusion(build_conclusion(s)) + tiles + cmp_ + bigger + extra,
                available=(available or set()) | {"Simulation.html"},
                sample=bool(s.get("sample")))
