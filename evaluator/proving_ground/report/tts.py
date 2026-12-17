"""Stage 4 report: OfflineTTS.html, matching docs/report-mocks/OfflineTTS.html."""

from __future__ import annotations

from ..stt.metrics import mask_digits
from .layout import conclusion, e, page, section, table
from .stt import PLAY, PLAY_JS, num, pct


def _f(v, digits=1) -> str:
    return "—" if v is None else f"{v:.{digits}f}"


def _ms(v) -> str:
    return "—" if v is None else f"{v:,.0f}"


def _line(line: str) -> str:
    enc, rate = line.split("/")
    name = {"mulaw": "µ-law", "alaw": "A-law", "pcm": "PCM"}.get(enc, enc)
    return f"{int(rate) / 1000:g} kHz {name}"


def _join(labels: list[str]) -> str:
    return labels[0] if len(labels) == 1 else ", ".join(labels[:-1]) + " and " + labels[-1]


def build_conclusion(s: dict) -> str:
    vs = s["vendors"]
    parts = []
    if not s["judge"]["counts_shown"]:
        parts.append(f"Error counts are withheld: {s['judge']['withheld_because']}.")
    else:
        scored = [v for v in vs if v["errors_per_100_terms"] is not None]
        if scored:
            low = min(round(v["errors_per_100_terms"], 1) for v in scored)
            best = [v["label"] for v in scored if round(v["errors_per_100_terms"], 1) == low]
            verb = "makes" if len(best) == 1 else "tie for"
            parts.append(f"{_join(best)} {verb} the fewest TTS errors "
                         f"({_f(low)} per 100 terms).")
        nums = [v for v in vs if v["number_date_reading"] is not None]
        if nums:
            top = max(round(v["number_date_reading"], 3) for v in nums)
            best = [v["label"] for v in nums if round(v["number_date_reading"], 3) == top]
            parts.append(f"{_join(best)} read{'s' if len(best) == 1 else ''} numbers and "
                         f"dates best ({pct(top, 0)} right).")
    fast = [v for v in vs if v["first_audio_ms"]["p50"] is not None]
    if fast:
        quick = min(fast, key=lambda v: v["first_audio_ms"]["p50"])
        parts.append(f"{quick['label']} is fastest to first audio at P50 "
                     f"({_ms(quick['first_audio_ms']['p50'])} ms).")
    errs = [v for v in vs if v["vendor_errors"]]
    if errs:
        parts.append("Vendor errors: " + ", ".join(f"{v['label']} {v['vendor_errors']}"
                                                   for v in errs) + ".")
    if s["judge"]["agreement"] is not None and s["judge"]["agreement"] < 0.95:
        parts.append(f"The judge agreed with itself on only {pct(s['judge']['agreement'], 0)} "
                     "of clips over repeats, under the 95% bar; treat counts as indicative.")
    return " ".join(parts) or "No vendor rendered any clip."


def _how(s: dict) -> str:
    it = s["items"]
    cal = s["judge"]["calibration"] or {}
    steps = [
        ("Mine terms.", f"The {it['terms']:,} most frequent names, brands, amounts, dates and "
                        f"code-mixed words in agent logs, plus {it['turns']:,} agent turns and "
                        f"{it['fixed']:,} fixed number and date sentences"),
        ("Render.", "Each vendor speaks each term inside a carrier sentence, at "
                    f"{_line(s['settings']['line'])} over its streaming endpoint"),
        ("Judge.", "An audio LLM hears each clip together with the text it was given and "
                   "answers: was there a TTS error? If yes, it names the type and the words "
                   f"affected. Each clip is judged {s['settings']['repeats']} times"),
        ("Count.", "Errors per 100 terms by vendor and type; every flagged clip is kept with "
                   "its audio"),
    ]
    ol = ('<ol style="margin: 0; padding-left: 20px; font-size: 14px; line-height: 1.6; '
          'color: #1F2937; display: flex; flex-direction: column; gap: 6px">'
          + "".join(f"<li><b>{e(a)}</b> {e(b)}</li>" for a, b in steps) + "</ol>")
    gold = cal.get("gold_name") or "the gold set"
    rows = [[e(f"Precision on {gold}"),
             num(pct(cal.get("precision"), 0))],
            [e("Recall on the same set"), num(pct(cal.get("recall"), 0))],
            [e(f"Same verdict on all {s['settings']['repeats']} repeats"),
             num(pct(s["judge"]["agreement"], 0))]]
    tbl = table([("Judge check", "70%"), ("Result", "30%")], rows)
    owner = cal.get("gold_maintainer")
    intro = ((f"The judge is checked once against a gold set {owner} maintains, not per "
              "customer. " if owner else "The judge is checked once against a labelled gold "
              "set, not per customer. ") +
             "Error types: mispronunciation, number or date reading, skipped or added words, "
             f"wrong language or script, audio glitch. Judge: {s['judge']['model']}, a model "
             "from no vendor under test.")
    if not s["judge"]["counts_shown"]:
        intro += f" Error counts are withheld: {s['judge']['withheld_because']}."
    return section("How TTS errors are caught", ol + f'<div style="margin-top: 14px">{tbl}</div>',
                   intro)


def _results(s: dict) -> str:
    rows = []
    for v in s["vendors"]:
        t = v["first_audio_ms"]
        rows.append([e(v["label"]), num(_f(v["errors_per_100_terms"])),
                     num(pct(v["number_date_reading"], 0)), num(_f(v["skipped_per_100_turns"])),
                     num(" / ".join(_ms(t[k]) for k in ("p10", "p50", "p90", "p99"))),
                     num(_ms(v["stop_after_interrupt_ms"]))])
    pace = ("LLM tokens replayed at their logged pace" if all(
        v["token_pace"] == "logged" for v in s["vendors"]) else  # noqa: S105
        "LLM tokens replayed at an estimated pace (the export has no token timings)")
    return section("Results by vendor", table(
        [("Vendor", "24%"), ("TTS errors per 100 terms", "14%"),
         ("Number and date reading", "14%"), ("Skipped or added words per 100 turns", "14%"),
         ("First audio P10 / P50 / P90 / P99 ms", "20%"), ("Stop after interrupt P50 ms", "14%")],
        rows), f"{pace}; first audio is timed from the first token.")


def _errors_load(s: dict) -> str:
    rows = []
    for v in s["vendors"]:
        ld = v.get("load") or {}
        rows.append([e(v["label"]), num(f"{v['vendor_errors']:,}"),
                     num(f"{v['client_hangups']:,}"),
                     num(", ".join(map(str, v["close_codes"])) or "none"),
                     num(f"{ld['streams']:,}" if ld else "—"),
                     num(f"{_ms(ld.get('p50'))} / {_ms(ld.get('p90'))}" if ld else "—")])
    return section("Errors and load", table(
        [("Vendor", "26%"), ("Vendor errors", "13%"), ("Client hang-ups", "13%"),
         ("Close codes", "14%"), ("Parallel streams", "14%"), ("First audio under load P50 / "
                                                               "P90 ms", "20%")], rows),
        "Client hang-ups are streams the runner closed itself; they are not vendor errors.")


def _found(s: dict) -> str:
    if not s["errors_found"]:
        return ""
    # Agent text can carry a customer's account or phone number; synthetic sentences cannot.
    rows = []
    for x in s["errors_found"][:30]:
        text = x["text"] if x.get("kind") == "fixed" else mask_digits(x["text"])
        rows.append([e(x["vendor"].replace(" (incumbent)", "")), e(text), e(x["type"]),
                     e(x["note"]), PLAY.format(label=e(text), src=e(x["clip"]))])
    return section("Errors found", table(
        [("Vendor", "14%"), ("Text sent", "26%"), ("Error type", "16%"), ("Judge's note", "30%"),
         ("Audio", "14%")], rows))


def render_tts(s: dict, available: set[str] | None = None) -> str:
    ctx = s.get("context", {})
    body = (conclusion(build_conclusion(s)) + _how(s) + _results(s) + _errors_load(s)
            + _found(s) + PLAY_JS)
    return page(
        title="Stage 4 offline TTS", current="OfflineTTS.html",
        h1="Stage 4 · Offline TTS: errors, numbers and latency on your own text",
        lede="Every candidate speaks the same script terms and agent turns. An audio LLM "
             "judge listens to each clip with the text it was given and flags any TTS error.",
        context=" · ".join(e(b) for b in (ctx.get("customer"), ctx.get("agent")) if b),
        body=body, available=(available or set()) | {"OfflineTTS.html"},
        sample=bool(s["settings"].get("replay")))
