"""Live views: Shadow.html, Canary.html, Latency.html and Scorecard.html, matching
docs/report-mocks. Built from scorecards.jsonl and shadow.jsonl only."""

from __future__ import annotations

import json
from datetime import datetime

from ..stt.metrics import mask_digits
from .layout import conclusion, e, page, section, table
from .stt import num

_CHIP = {"Pass": "ok", "All pass": "ok", "Fail": "bad", "Info": "neu", "Too early": "neu",
         "Not shadowed": "neu", "No data": "neu", "Not yet": "warn"}
COLOURS = {"endpoint_ms": ("Endpointing", "#6B7280"), "bvc_ms": ("BVC", "#A16207"),
           "stt_final_ms": ("STT", "#0E7490"), "llm_first_token_ms": ("LLM", "#4338CA"),
           "tts_first_audio_ms": ("TTS", "#1F4FD1"), "transport_ms": ("Transport", "#9CA3AF")}


def _chip(text: str) -> str:
    cls = _CHIP.get(text, "bad" if text.startswith("Fails") else "neu")
    return f'<span class="chip {cls}">{e(text)}</span>'


def _pct(v, digits=2) -> str:
    return "—" if v is None else f"{v * 100:.{digits}f}%"


def _ms(v, sign=False) -> str:
    if v is None:
        return "—"
    return (f"{v:+,.0f}" if sign else f"{v:,.0f}").replace("-", "−") + " ms"


def _val(v, unit) -> str:
    if unit == "pct":
        return _pct(v, 1 if v is not None and v > 0.05 else 2)
    if unit == "ms":
        return _ms(v)
    if unit == "count":
        return "—" if v is None else f"{v:,}"
    return "—" if v is None else f"{v:.2f}"


def _tile(label: str, value: str, note: str) -> str:
    return ('<div style="background: #FFFFFF; border: 1px solid #E3E5EA; border-radius: 12px; '
            'padding: 16px"><div style="font-size: 12px; color: #4B5563; font-weight: 500">'
            f'{e(label)}</div><div style="font-size: 24px; font-weight: 700; margin-top: 6px; '
            f'color: #111827">{e(value)}</div><div style="font-size: 12.5px; color: #4B5563; '
            f'margin-top: 4px">{e(note)}</div></div>')


def _tiles(*tiles: str) -> str:
    return ('<section aria-label="Key results" style="display: grid; grid-template-columns: '
            'repeat(auto-fit, minmax(220px, 1fr)); gap: 12px">' + "".join(tiles) + "</section>")


def _ctx(ctx: dict) -> str:
    return " · ".join(e(x) for x in (ctx.get("customer"), ctx.get("agent")) if x)


def _button(href: str, label: str) -> str:
    return (f'<a href="{e(href)}" style="align-self: flex-start; display: inline-flex; '
            'align-items: center; min-height: 44px; padding: 0 16px; background: #111827; '
            'color: #FFFFFF; border-radius: 10px; text-decoration: none; font-weight: 600; '
            f'font-size: 14px">{e(label)}</a>')


# --- Shadow ----------------------------------------------------------------------------------

def render_shadow(s: dict, available=None) -> str:
    vendors = " and ".join(s.get("labels") or s["vendors"]) or "the leaders"
    if s["failed"]:
        concl = (f"Shadow found a problem: {', '.join(s['failed'])}. Keep the canary closed "
                 "and fix it before running shadow again.")
    elif not s["enough"]:
        concl = (f"No gate fails so far, but shadow has {s['sampled']:,} sampled turns over "
                 f"{s['hours']:.0f} hours; it needs {s['minimum']['turns']:,} turns and "
                 f"{s['minimum']['hours']:.0f} hours including a peak. Keep it running.")
    else:
        concl = (f"{vendors} held up at peak: error rates within the gate, no connection-limit "
                 "closes, and no measurable effect on live latency. The canary can open. "
                 "Latency detail is on the Latency and errors view.")
    peak = f"{s['peak_inflight']:,}" + (f" / {s['key_limit']:,}" if s["key_limit"] else "")
    tiles = _tiles(
        _tile("Sampled turns", f"{s['sampled']:,}",
              f"{(s['share'] or 0) * 100:.0f}% of {s['live_turns']:,}"),
        _tile("Peak concurrency", peak, "Shadow key"),
        _tile("Limit closes", f"{s['limit_closes']:,}", "1008, 4029, 429"),
        _tile("Effect on live calls", _ms(s["live_effect_ms"], sign=True),
              "P90 voice-to-voice"))
    rows = []
    for r in s["rows"]:
        a = "—" if r["a"] is None else _val(r["a"], r["unit"])
        b = _ms(r["b"], sign=True) if r["unit"] == "ms" else _val(r["b"], r["unit"])
        rows.append([e(r["gate"]), num(a), num(b), num(r["limit"]), _chip(r["result"])])
    m = s["minimum"]
    gates = section("Gates to open the canary", table(
        [("Gate", "36%"), ("Incumbents (live)", "16%"), ("Leaders (shadow)", "16%"),
         ("Limit", "16%"), ("Result", "16%")], rows),
        f"An arm with no shadowed turns shows Not shadowed. Below {m['turns']:,} sampled "
        f"turns or {m['hours']:g} hours including a peak, the canary stays closed whatever "
        "the gates say.")
    lede = (f"{vendors} received a {(s['share'] or 0) * 100:.0f}% sample of live turns for "
            f"{s['hours']:.0f} hours, on a separate key with its own quota. Their output was "
            "discarded; callers heard only the incumbents.")
    return page(title="Stage 6 shadow", current="Shadow.html",
                h1=f"Stage 6 · Shadow: the leaders beside {(s['share'] or 0) * 100:.0f}% of "
                   "live turns", lede=lede, context=_ctx(s.get("context", {})),
                body=conclusion(concl) + tiles + gates + _button("Latency.html",
                                                                 "Open latency and errors"),
                available=(available or set()) | {"Shadow.html"}, sample=s.get("sample", False))


# --- Canary ----------------------------------------------------------------------------------

def render_canary(s: dict, available=None) -> str:
    s = {"incumbent_label": s["incumbent"], "candidate_label": s["candidate"], "arm": "TTS",
         **s}
    cur = s["current"] or {}
    share = cur.get("stage", "").replace("canary-", "")
    if s["failed"]:
        concl = (f"{', '.join(s['failed'])} failed after {s['canary_calls']:,} canary calls. "
                 f"Revert now: set {s['route_key']} to {s['incumbent']}.")
    elif s["stage_ready"]:
        concl = (f"All gates pass after {s['canary_calls']:,} canary calls and the "
                 f"{share}% stage has its minimum time and volume. Move to the next share.")
    else:
        need = cur.get("need") or {}
        concl = (f"All gates pass after {s['canary_calls']:,} canary calls. Hold at {share}% "
                 f"until {need.get('hours', 0) / 24:.0f} days and {need.get('calls', 0):,} "
                 "calls, then move on.")
    early = [r["measure"] for r in s["rows"] if r["result"] == "Too early"]
    if early:
        concl += f" {', '.join(early)} needs more calls to read."
    rows = []
    for r in s["rows"]:
        rows.append([e(r["measure"]), num(_val(r["a"], r["unit"])), num(_val(r["b"], r["unit"])),
                     num(r["gate"]), _chip(r["result"])])
    gates = section("Gates, canary against control", table(
        [("Measure", "30%"), (f"Control ({s['incumbent_label']})", "17%"),
         (f"Canary ({s['candidate_label']})", "17%"), ("Gate", "18%"), ("Result", "18%")],
        rows), f"Until automatic return ships, the on-call engineer reverts by setting "
               f"{s['route_key']} to {s['incumbent']}; every new call is on the incumbent "
               "within a minute.")
    stages = section("Stages so far", table(
        [("Stage", "34%"), ("Canary calls", "20%"), ("Control calls", "20%"), ("Gates", "26%")],
        [[e(x["stage"].replace("canary-", "") + "%" if x["stage"].startswith("canary-")
            else x["stage"]), num(f"{x['canary']:,}"), num(f"{x['control']:,}"),
          _chip(x["gates"])] for x in s["stages"]]))
    version = ", ".join(s["versions"]) or "one agent version"
    lede = (f"Agent version {version} serves the canary with {s['candidate_label']}. The "
            f"routing hook reads {s['route_key']} at call start; each call keeps one vendor.")
    return page(title="Stage 7 canary", current="Canary.html",
                h1=f"Stage 7 · Canary: {share}% of calls on the {s['arm']} leader", lede=lede,
                context=_ctx(s.get("context", {})), body=conclusion(concl) + gates + stages,
                available=(available or set()) | {"Canary.html"}, sample=s.get("sample", False))


# --- Latency and errors ----------------------------------------------------------------------

def _comp(st: dict, field: str) -> dict | None:
    return next((c for c in st["components"] if c["field"] == field), None)


def _bar(st: dict, name: str) -> str:
    v2v = _comp(st, "v2v_ms")
    parts = [(f, _comp(st, f)) for f in COLOURS]
    parts = [(f, c) for f, c in parts if c]
    total = sum(c["p50"] for _, c in parts) or 1
    width = max(total, v2v["p50"] if v2v else 0) or 1
    segs = "".join(
        f'<div title="{COLOURS[f][0]} {c["p50"]:,.0f} ms" '
        f'style="width: {c["p50"] / width * 100:.1f}%; background: {COLOURS[f][1]}; '
        'height: 28px"></div>' for f, c in parts)
    head = f"{e(name)} · P50 {_ms(v2v['p50']) if v2v else '—'}"
    return (f'<div><div style="font-size: 13px; font-weight: 600; margin-bottom: 6px">{head}'
            '</div><div style="display: flex; border-radius: 6px; overflow: hidden; '
            f'background: #EEF0F3">{segs}</div></div>')


def render_latency(s: dict, available=None) -> str:
    sts = s["stacks"]
    a, b = (sts + [None, None])[:2]
    for x in sts:
        x.setdefault("role", x["label"])
    names = [x["role"] for x in sts]
    filters = ('<div role="group" aria-label="Filters" style="display: flex; flex-wrap: wrap; '
               'gap: 8px">' + "".join(
                   f'<button type="button" class="play" style="min-height: 36px; padding: 0 '
                   f'12px">{e(f)}</button>' for f in s.get("filters", [])) + "</div>")
    va = _comp(a, "v2v_ms") if a else None
    vb = _comp(b, "v2v_ms") if b else None
    if va and vb:
        d50, d99 = vb["p50"] - va["p50"], vb["p99"] - va["p99"]
        word = lambda d: f"{abs(d):,.0f} ms {'faster' if d < 0 else 'slower'}"  # noqa: E731
        comps = {f: (_comp(a, f), _comp(b, f)) for f in COLOURS}
        saves = {f: x["p50"] - y["p50"] for f, (x, y) in comps.items() if x and y}
        added = [f for f, (x, y) in comps.items() if y and not x]
        largest = max((c for c in b["components"] if c["field"] in COLOURS),
                      key=lambda c: c["p50"], default=None)
        concl = f"The {names[1]}' stack is {word(d50)} at P50 and {word(d99)} at P99"
        if added:
            concl += ", despite " + ", ".join(
                f"{_comp(b, f)['p50']:,.0f} ms added by {COLOURS[f][0]}" for f in added)
        concl += "."
        if saves and max(saves.values()) > 0:
            top = max(saves, key=saves.get)
            concl += f" {COLOURS[top][0]} is the largest saving"
            if largest:
                concl += (f"; {COLOURS[largest['field']][0]} is now the largest component and "
                          "the next place to cut")
            concl += "."
        diffs = [abs((b["errors"][k] or 0) - (a["errors"][k] or 0)) for k in b["errors"]]
        concl += f" Error rates are within {max(diffs) * 100:.2f} points of the {names[0]}."
        tiles = _tiles(*[_tile(f"Voice-to-voice P{p}", _ms(vb[f"p{p}"]),
                               f"{names[0].capitalize()} {_ms(va[f'p{p}'])}")
                         for p in (50, 90, 99)],
                       _tile("Turns failed end to end", _pct(b["failed_turns"]),
                             f"{names[0].capitalize()} {_pct(a['failed_turns'])}"))
    else:
        concl, tiles = "Only one stack in this window; nothing to compare.", ""
    legend = ('<div style="display: flex; flex-wrap: wrap; gap: 14px; font-size: 12.5px; '
              'color: #374151">' + "".join(
                  f'<span style="display: inline-flex; align-items: center; gap: 6px"><span '
                  f'style="width: 10px; height: 10px; border-radius: 2px; background: {c}">'
                  f'</span>{e(n)}</span>' for n, c in COLOURS.values()) + "</div>")
    bars = section("Where the time goes, P50", '<div style="display: flex; flex-direction: '
                   'column; gap: 14px">' + "".join(_bar(x, x["role"].capitalize())
                                                   for x in sts) + legend + "</div>")
    per = "".join(section(f"{x['role'].capitalize()}: {x['label']}", table(
        [("Component (ms)", "40%"), ("P10", "15%"), ("P50", "15%"), ("P90", "15%"),
         ("P99", "15%")],
        [[e(c["label"])] + [num(f"{c[f'p{p}']:,.0f}") for p in (10, 50, 90, 99)]
         for c in x["components"]])) for x in sts)
    err_rows = []
    if a and b:
        for k, label, kinds in (("stt", "STT", "Socket resets, 5xx"),
                                ("llm", "LLM", "Timeouts, 5xx"),
                                ("tts", "TTS", "5xx, empty audio")):
            err_rows.append([e(label), num(_pct(a["errors"][k])), num(_pct(b["errors"][k])),
                             e(kinds)])
        err_rows += [
            [e("Connection-limit closes"), num(f"{a['limit_closes']:,}"),
             num(f"{b['limit_closes']:,}"), e("1008, 4029, 429")],
            [e("Turns that failed end to end"), num(_pct(a["failed_turns"])),
             num(_pct(b["failed_turns"])), e("Any component error with no fallback")],
            [e("Client hang-ups (not vendor errors)"), num(_pct(a["client_hangups"], 1)),
             num(_pct(b["client_hangups"], 1)), e("499, broken pipe")]]
    errs = section("Error rates by component", table(
        [("Component", "34%"), (names[0].capitalize() if names else "", "18%"),
         (names[1].capitalize() if len(names) > 1 else "", "18%"), ("Main types", "30%")],
        err_rows)) if err_rows else ""
    return page(title="Latency and errors", current="Latency.html",
                h1="Latency and errors: end to end and by component",
                lede="Measured on every turn from per-turn timestamps. Percentiles are per "
                     "component; the end-to-end row is measured directly, so it is not the "
                     "sum of the rows above it.", context=_ctx(s.get("context", {})),
                body=filters + conclusion(concl) + tiles + bars + per + errs,
                available=(available or set()) | {"Latency.html"}, sample=s.get("sample", False))


# --- Scorecard -------------------------------------------------------------------------------

def render_scorecard(card: dict, available=None, context=None, sample=False) -> str:
    rec = {k: v for k, v in card.items() if not k.startswith("_")}
    for t in rec.get("turn_timings", []):
        if t.get("caller"):
            t["caller"] = mask_digits(t["caller"])
    turns = rec.get("turn_timings", [])
    slow = max((t["v2v_ms"] for t in turns if t.get("v2v_ms") is not None), default=None)
    errs = sum(rec["vendor_errors"].values())
    barge = [ev for t in turns for ev in t.get("events", []) if ev.lower().startswith("barge")]
    bits = []
    if slow is not None:
        bits.append(f"every turn under {slow / 1000:.1f} s voice to voice" if slow < 1500 else
                    f"slowest turn {slow:,.0f} ms voice to voice")
    if barge:
        bits.append(f"{len(barge)} barge-in{'s' if len(barge) > 1 else ''} handled")
    bits.append("no vendor errors" if not errs else f"{errs} vendor error(s)")
    if rec.get("client_hangup"):
        bits.append("the caller hung up (not a vendor error)")
    concl = ("A normal call: " if not errs and not rec.get("client_hangup") else "") + \
        ", ".join(bits) + (f"; outcome {rec['outcome'].replace('_', ' ')}."
                           if rec.get("outcome") else ".")
    vendor = rec["tts"].get("model") or rec["tts"].get("vendor") or ""
    tiles = _tiles(
        _tile("Call", rec["call_id"], f"{rec['stage']} · {vendor}"),
        _tile("Duration", f"{rec.get('duration_s', 0):.1f} s", f"{rec['turns']} turns"),
        _tile("Voice-to-voice P50", _ms(rec.get("v2v_p50_ms")), "Caller stop → agent audio"),
        _tile("Outcome", (rec.get("outcome") or "—").replace("_", " ").capitalize(),
              "Team's own field"))
    rows = []
    for i, t in enumerate(turns, start=1):
        clock = datetime.fromisoformat(t["t"]).strftime("%H:%M:%S.%f")[:-3]
        rows.append([num(str(i)), num(clock), e(t.get("caller") or "Agent greeting"),
                     *[num(_ms(t.get(f))[:-3] if t.get(f) is not None else "—")
                       for f in ("endpoint_ms", "stt_final_ms", "llm_first_token_ms",
                                 "tts_first_audio_ms", "v2v_ms")],
                     e(", ".join(t.get("events", [])))])
    tz = turns[0]["t"][-6:] if turns else ""
    tbl = section("Turns", table(
        [("Turn", "6%"), (f"Started ({'IST' if tz == '+05:30' else 'UTC' + tz})", "12%"),
         ("Caller said", "18%"), ("Endpoint ms", "9%"), ("STT final ms", "9%"),
         ("LLM first token ms", "10%"), ("TTS first audio ms", "10%"),
         ("Voice-to-voice ms", "10%"), ("Events", "16%")], rows))
    line = json.dumps(rec, ensure_ascii=False, separators=(",", ":"))
    pre = ('<pre style="margin: 0; background: #0F172A; color: #E2E8F0; border-radius: 10px; '
           "padding: 14px; font-family: 'JetBrains Mono', monospace; font-size: 12.5px; "
           f'line-height: 1.6; white-space: pre-wrap; word-break: break-all">{e(line)}</pre>')
    return page(title=f"Call {rec['call_id']}", current="Scorecard.html",
                h1="Call scorecard: one line per call, written when it ends",
                lede="The record every live view is built from. Open any call from the canary "
                     "or shadow tables.", context=_ctx(context or {}),
                body=conclusion(concl) + tiles + tbl + section(
                    "Record as written (scorecards.jsonl)", pre),
                available=(available or set()) | {"Scorecard.html"}, sample=sample)
