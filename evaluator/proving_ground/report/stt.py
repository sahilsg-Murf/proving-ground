"""Stage 2 report: OfflineSTT.html, matching docs/report-mocks/OfflineSTT.html."""

from __future__ import annotations

from ..stt.metrics import BUCKETS
from .layout import conclusion, e, page, section, table

PLAY = ('<button type="button" class="play" aria-label="Play {label}" data-src="{src}">'
        '<svg width="10" height="10" viewBox="0 0 10 10" aria-hidden="true" '
        'style="margin-right: 4px"><path d="M2 1l7 4-7 4z" fill="#1F2937"/></svg>Play</button>')
PLAY_JS = """<script>
document.querySelectorAll('button.play[data-src]').forEach(function (b) {
  b.addEventListener('click', function () { new Audio(b.dataset.src).play(); });
});
</script>"""


def num(text) -> str:
    return f'<span class="num">{e(text)}</span>'


def pct(value, digits=1) -> str:
    return "—" if value is None else f"{value * 100:.{digits}f}%"


def _ms(v) -> str:
    return "—" if v is None else f"{v:.0f}"


def _stamp(seconds: float) -> str:
    s = int(seconds)
    return f"{s // 60:02d}:{s % 60:02d}"


def _short(label: str) -> str:
    """Column label in narrow tables: drop the company word when the model names it."""
    words = label.replace(" (incumbent)", "").split()
    return " ".join(words[1:]) if len(words) > 1 else label


def build_conclusion(s: dict) -> str:
    vendors = [v for v in s["vendors"] if v["wer"] is not None]
    if not vendors:
        return "No vendor produced scorable transcripts. Check the errors below."
    ranked = sorted(vendors, key=lambda v: v["wer"])
    best = ranked[0]
    parts = [f"{best['label']} has the lowest word error rate overall ({pct(best['wer'])})."]
    for key in ("hi-deva", "hi-latn", "en", "mixed"):
        scored = [(v["wer_by_bucket"].get(key, {}).get("wer"), v) for v in vendors]
        scored = [(w, v) for w, v in scored if w is not None]
        if len(scored) > 1:
            w, v = min(scored, key=lambda x: x[0])
            if v is not best:
                second = sorted(x[0] for x in scored)[1]
                parts.append(f"On {BUCKETS[key]}, {v['label']} is best by "
                             f"{(second - w) * 100:.1f} points.")
    script = [v for v in vendors if v["script_match"] is not None and v["script_match"] < 0.9]
    for v in script:
        parts.append(f"{v['label']}: {pct(1 - v['script_match'], 0)} of its Hindi comes back in "
                     "a different script from the reference.")
    near = [v["label"] for v in ranked
            if v["wer"] - best["wer"] <= 0.02 and v["role"] != "incumbent"]
    if near:
        parts.append("Candidates within 2 points of the lowest: " + ", ".join(near) + ".")
    if not all(v["latency_measured"] for v in vendors):
        parts.append("Time to final was not measured: audio was not streamed at recorded speed.")
    return " ".join(parts)


def _refs_section(s: dict) -> str:
    r = s["references"]
    total = r["recorded"] or 1
    teachers = ", ".join(r["teachers"]) or "none"
    intro = []
    if r.get("judge_gold_agreement") is not None:
        intro.append(f"Judge agreement with the gold set: {r['judge_gold_agreement'] * 100:.1f}%.")
    intro.append("A teacher or judge from a vendor tested in this run is never used.")
    if r["excluded"]:
        intro.append("Excluded here: " + "; ".join(r["excluded"]) + ".")
    if r.get("reduced"):
        intro.append("Fewer teachers than configured took part, so references rest on a "
                     "reduced set.")
    ex = s["export"]
    steps = [
        ("Collect.", f"{ex['caller_utterances']:,} caller utterances from {ex['calls']:,} recorded "
                     f"calls; {ex['stt_ready_calls']:,} calls have a separate caller channel"),
        ("Teacher pass.", f"Transcription models that are not tested in this run write a "
                          f"reference each ({teachers})"),
        ("Judge.", f"An audio-capable model ({r['judge'] or 'none'}) listens to each clip and "
                   "scores the references; disagreements are re-checked"),
        ("Clean.", "Each row is kept, fixed, masked or dropped"),
        ("Synthetic.", f"{r['synthetic']:,} clip{'s' if r['synthetic'] != 1 else ''} rendered "
                       "from text with known answers"),
    ]
    ol = ('<ol style="margin: 0; padding-left: 20px; font-size: 14px; line-height: 1.6; '
          'color: #1F2937; display: flex; flex-direction: column; gap: 6px">'
          + "".join(f"<li><b>{e(a)}</b> {e(b)}</li>" for a, b in steps) + "</ol>")
    rows = [
        [e("Kept as written"), num(f"{r['kept']:,}"), num(pct(r["kept"] / total))],
        [e("Fixed by judge"), num(f"{r['fixed']:,}"), num(pct(r["fixed"] / total))],
        [e("Masked (unclear words)"), num(f"{r['masked']:,}"), num(pct(r["masked"] / total))],
        [e("Dropped"), num(f"{r['dropped']:,}"), num(pct(r["dropped"] / total))],
        [e("Synthetic, known text"), num(f"{r['synthetic']:,}"), "—"],
    ]
    tbl = table([("Reference set", "50%"), ("Utterances", "25%"), ("Share", "25%")], rows)
    return section("How references are built", ol + f'<div style="margin-top: 14px">{tbl}</div>',
                   " ".join(intro))


def _results(s: dict) -> str:
    rows = []
    for v in s["vendors"]:
        t = v["time_to_final_ms"]
        rows.append([e(v["label"]), num(pct(v["wer"])), num(pct(v["entities"], 0)),
                     num(pct(v["short_replies"], 0)), num(pct(v["script_match"], 0)),
                     num(f"{_ms(t['p50'])} / {_ms(t['p90'])} / {_ms(t['p99'])}"),
                     num(pct(v["early_cutoffs"]))])
    st = s["settings"]
    pace = (f"Streamed at {st['speed']:g}× recorded speed" if st["speed"] > 0
            else "Streamed without pacing")
    if st.get("replay"):
        pace = "Replayed from scripts, not live services"
    intro = (f"{pace}, 20 ms chunks. "
             + ("Speech start and stop are marked from the export's turn times (oracle VAD), "
                "so every vendor is finalised at the same moments." if st["vad"] == "oracle"
                else "No speech marks are sent; each vendor's own endpointing decides."))
    return section("Results by vendor", table(
        [("Vendor", "24%"), ("Word error rate", "12%"), ("Entities", "10%"),
         ("Short replies", "11%"), ("Script match", "11%"),
         ("Time to final P50 / P90 / P99 ms", "20%"), ("Early cut-offs", "12%")], rows), intro)


def _by_language(s: dict) -> str:
    vendors = s["vendors"]
    keys = [k for k in BUCKETS if any(k in v["wer_by_bucket"] for v in vendors)]
    if not keys:
        return ""
    rows = []
    for k in keys:
        n = max(v["wer_by_bucket"].get(k, {}).get("utterances", 0) for v in vendors)
        rows.append([e(BUCKETS[k]), num(f"{n:,}")]
                    + [num(pct(v["wer_by_bucket"].get(k, {}).get("wer"))) for v in vendors])
    w = round(52 / max(1, len(vendors)))
    return section("Word error rate by language", table(
        [("Language", "34%"), ("Utterances", "14%")] + [(_short(v["label"]), f"{w}%")
                                                        for v in vendors], rows))


def _errors(s: dict) -> str:
    rows = [[e(v["label"]), num(f"{v['calls']:,}"), num(f"{v['vendor_errors']:,}"),
             num(f"{v['client_hangups']:,}"), num(pct(v["missing_finals"])),
             num(pct(v["late_finals"]))] for v in s["vendors"]]
    return section("Errors and timing", table(
        [("Vendor", "28%"), ("Calls", "12%"), ("Vendor errors", "15%"),
         ("Client hang-ups", "15%"), ("No final", "15%"), ("Final after 2 s", "15%")], rows),
        "Client hang-ups are streams the runner closed itself; they are not vendor errors.")


def _boosting(s: dict) -> str:
    rows = []
    for b in s.get("keyword_boosting") or []:
        diff = (None if b["with"] is None or b["without"] is None
                else (b["with"] - b["without"]) * 100)
        rows.append([e(b["label"]), num(pct(b["with"], 0)), num(pct(b["without"], 0)),
                     num("—" if diff is None else f"{diff:+.0f} pts")])
    if not rows:
        return ""
    return section("Keyword boosting", table(
        [("Vendor", "34%"), ("Entities, with hints", "22%"), ("Entities, without hints", "22%"),
         ("Difference", "22%")], rows),
        "The same audio run twice: with the team's product and account terms as hints, "
        "and with no hints.")


def _load(s: dict) -> str:
    rows = [[e(x["label"]), num(f"{x['streams']:,}"), num(f"{x['vendor_errors']:,}"),
             num(f"{x['client_hangups']:,}"),
             num(", ".join(str(c) for c in x["close_codes"]) or "none"),
             num(f"{_ms(x['p50'])} / {_ms(x['p90'])}")] for x in s.get("load") or []]
    if not rows:
        return ""
    return section("Load at peak concurrency", table(
        [("Vendor", "28%"), ("Parallel streams", "14%"), ("Vendor errors", "14%"),
         ("Client hang-ups", "14%"), ("Close codes", "14%"),
         ("Time to final P50 / P90 ms", "16%")], rows),
        "The longest call streamed many times at once to each vendor.")


def _largest(s: dict) -> str:
    if not s["largest_errors"]:
        return ""
    labels = [v["label"] for v in s["vendors"]]
    rows = []
    for x in s["largest_errors"]:
        where = (f"{x['call_id']} · {_stamp(x['at'])}" if x["kind"] == "recorded"
                 else f"synthetic · {x['utterance_id']}")
        audio = PLAY.format(label=e(where), src=e(x["clip"])) if x.get("clip") else "—"
        rows.append([e(where), e(x["said"]), e(x["reference"])]
                    + [e(x["hyps"].get(lbl, "")) for lbl in labels] + [audio])
    w = round(41 / max(1, len(labels)))
    return section("Largest errors", table(
        [("Call · time", "12%"), ("Caller said", "22%"), ("Reference", "12%")]
        + [(_short(lbl), f"{w}%") for lbl in labels] + [("Audio", "13%")], rows),
        "Caller said is the machine reference; Reference shows the words scored, after "
        "normalisation. Long digit runs are masked.")


def render_stt(s: dict, available: set[str] | None = None) -> str:
    ctx = s.get("context", {})
    bits = [ctx.get("customer"), ctx.get("agent"), ctx.get("stack")]
    body = (conclusion(build_conclusion(s)) + _refs_section(s) + _results(s) + _by_language(s)
            + _boosting(s) + _errors(s) + _load(s) + _largest(s) + PLAY_JS)
    return page(
        title="Stage 2 offline STT", current="OfflineSTT.html",
        h1="Stage 2 · Offline STT: accuracy on your own caller audio",
        lede="Every candidate transcribes the same caller audio, streamed at recorded speed over "
             "its streaming endpoint. No person labels anything: references are built by machine "
             "teachers and an audio judge, and none of them is a candidate.",
        context=" · ".join(e(b) for b in bits if b), body=body,
        sample=bool(s["settings"].get("replay")),
        available=(available or set()) | {"OfflineSTT.html"})
