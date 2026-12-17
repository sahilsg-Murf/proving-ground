"""Stage 3 report: BVC.html, matching docs/report-mocks/BVC.html."""

from __future__ import annotations

from .layout import conclusion, e, page, section, table
from .stt import _short, num, pct


def _ms(v) -> str:
    return "—" if v is None else f"+{v:.0f} ms"


def _runs_on(c: dict) -> str:
    if c["kind"] == "none":
        return "—"
    if c["kind"] == "standalone" and c.get("cpu_share") is not None:
        return f"{c['runs_on'].capitalize()}, ~{c['cpu_share'] * 100:.0f}% of a core per call"
    return c["runs_on"].capitalize() if c["runs_on"].islower() else c["runs_on"]


def build_conclusion(s: dict) -> str:
    rows = s["compared"]
    none = next((c for c in rows if c["kind"] == "none"), None)
    others = [c for c in rows if c["kind"] != "none" and c["wer"] is not None]
    if not none or not others:
        return "Only the unfiltered audio was tested; add a filter arm to compare."
    parts = []
    better = [c for c in others if none["wer"] is not None and c["wer"] < none["wer"]]
    if len(better) == len(others):
        parts.append("Every filter lowers the word error rate on noisy calls.")
    best = min(others, key=lambda c: c["wer"])
    parts.append(f"{best['label']} gives the lowest error with {s['compare_stt']} "
                 f"({pct(best['wer'])} against {pct(none['wer'])} with no filter)"
                 + (f" and adds {best['added_latency_ms']:.0f} ms." if best["added_latency_ms"]
                    is not None else "."))
    fi0 = none["false_interruptions_per_10"]
    standalone = [c for c in others if c["kind"] == "standalone"]
    if standalone and fi0 is not None:
        lo = min(c["false_interruptions_per_10"] for c in standalone)
        parts.append(f"False interruptions fall from {fi0:.1f} to {lo:.1f} per 10 noisy calls "
                     "with a filter in front of VAD.")
    if any(c["kind"] == "inside_stt" for c in others):
        parts.append("A filter inside the STT runs after VAD, so it does not change false "
                     "interruptions.")
    return " ".join(parts)


def _compared(s: dict) -> str:
    rows = [[e(c["label"]), num(pct(c["wer"])),
             num("—" if c["false_interruptions_per_10"] is None
                 else f"{c['false_interruptions_per_10']:.1f}"),
             num(pct(c["early_cutoffs"])), num(_ms(c["added_latency_ms"])), e(_runs_on(c))]
            for c in s["compared"]]
    return section(f"Filters compared (STT: {_short(s['compare_stt'])})", table(
        [("Filter", "26%"), ("Word error rate, noisy calls", "16%"),
         ("False interruptions per 10 calls", "16%"), ("Early cut-offs", "12%"),
         ("Added latency, P50", "12%"), ("Runs on", "18%")], rows),
        f"The noisiest {s['settings']['share'] * 100:.0f}% of calls "
        f"({len(s['noisy_calls'])} of {s['calls_profiled']}), by speech-to-background level "
        "and caller-channel sound while the agent talks. False interruptions are VAD starts "
        "while the agent talks that no caller turn explains.")


def _matrix(s: dict) -> str:
    filters = s["filters"]
    rows = []
    for r in s["matrix"]:
        cells = []
        for f in filters:
            v = r["cells"].get(f["key"])
            cells.append("not available" if v is None and f["kind"] == "inside_stt"
                         else num(pct(v)))
        rows.append([e(_short(r["stt"]) if len(r["stt"].split()) > 1 else r["stt"])] + cells)
    w = round(70 / max(1, len(filters)))
    headers = [("STT", "30%")] + [("No filter" if f["kind"] == "none" else f["label"]
                                   .split(" (inside")[0], f"{w}%") for f in filters]
    return section("Each STT candidate, with and without a filter", table(headers, rows))


def _notes(s: dict) -> str:
    if not s["notes"]:
        return ""
    body = "".join(f'<p style="margin: 0 0 6px; font-size: 13.5px; color: #1F2937">{e(n)}</p>'
                   for n in s["notes"])
    return section("Not tested", body)


def render_bvc(s: dict, available: set[str] | None = None) -> str:
    ctx = s.get("context", {})
    body = conclusion(build_conclusion(s)) + _compared(s) + _matrix(s) + _notes(s)
    return page(
        title="Stage 3 noise and BVC", current="BVC.html",
        h1="Stage 3 · Noise and background voice cancellation",
        lede="The noisiest calls replayed through each noise filter and then each STT "
             "candidate. Agent-speaking windows replayed through VAD to count false "
             "interruptions from televisions, traffic and other voices.",
        context=" · ".join(e(b) for b in (ctx.get("customer"), ctx.get("agent")) if b),
        body=body, available=(available or set()) | {"BVC.html"},
        sample=bool(s["settings"].get("replay")))
