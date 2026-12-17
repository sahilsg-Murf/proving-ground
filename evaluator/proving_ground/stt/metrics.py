"""Score each vendor's finals against the references (tests S1 to S6)."""

from __future__ import annotations

import math
import re

from ..refs.model import MASK, Reference
from ..setup.lang import has_devanagari, roman_hindi_hits
from .normalise import normalise
from .wer import OK, Alignment, align, corpus_wer

BUCKETS = {"hi-deva": "Hindi (Devanagari)", "hi-latn": "Hindi (romanized)",
           "en": "English (India)", "mixed": "Code-mixed", "other": "Other"}
SHORT_MAX_WORDS = 2
_LATIN_WORD = re.compile(r"[A-Za-z]+")


def bucket(ref: Reference) -> str:
    text = ref.text.replace(MASK, " ")
    deva = has_devanagari(text)
    latin = [w.lower() for w in _LATIN_WORD.findall(text)]
    roman_hi = roman_hindi_hits(text)
    english = [w for w in latin if w not in roman_hi]
    lang = (ref.language or "").lower()
    if lang in ("mixed", "hi-en", "code-mixed"):
        return "mixed"
    if deva:
        return "mixed" if english else "hi-deva"
    if lang == "hi" or len(roman_hi) >= 2:
        return "mixed" if len(english) >= max(2, len(latin) // 3) and lang != "hi" else "hi-latn"
    if lang and lang not in ("en", "hi"):
        return "other"
    return "en"


def script_ok(ref_text: str, hyp_text: str) -> bool | None:
    """Is Hindi in the hypothesis in the reference's script? None if there is no Hindi."""
    ref_deva = has_devanagari(ref_text)
    if not ref_deva and len(roman_hindi_hits(ref_text)) < 2:
        return None
    if not hyp_text.strip():
        return None
    if ref_deva:
        return has_devanagari(hyp_text) and len(roman_hindi_hits(hyp_text)) < 2
    return not has_devanagari(hyp_text)


def entities_of(ref: Reference, ref_tokens: list[str], keywords: list[str]) -> list[list[str]]:
    ents = [normalise(e) for e in ref.entities]
    ents += [[t] for t in ref_tokens if t.isdigit() or re.fullmatch(r"\d+\.\d+", t)]
    lowered = " ".join(ref_tokens)
    for kw in keywords:
        k = normalise(kw)
        if k and f" {' '.join(k)} " in f" {lowered} ":
            ents.append(k)
    seen, out = set(), []
    for e in ents:
        if e and tuple(e) not in seen:
            seen.add(tuple(e))
            out.append(e)
    return out


def _contains(hay: list[str], needle: list[str]) -> bool:
    n = len(needle)
    return any(hay[i:i + n] == needle for i in range(len(hay) - n + 1))


def percentile(values: list[float], p: float) -> float | None:
    if not values:
        return None
    s = sorted(values)
    k = (len(s) - 1) * p / 100
    lo, hi = math.floor(k), math.ceil(k)
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


def _share(n: int, d: int) -> float | None:
    return n / d if d else None


def hyp_window(al: Alignment, a: int, b: int) -> str:
    """Hypothesis words aligned to reference positions [a, b), insertions inside included."""
    pos, words = 0, []
    for _op, r, h in al.ops:
        inside = a <= pos < b or (r is None and a < pos < b)
        if inside and h:
            words.append(h)
        if r is not None:
            pos += 1
    return " ".join(words)


def score_vendor(result: dict, refs: dict[str, Reference], keywords: list[str]) -> dict:
    alignments, by_bucket = [], {}
    ents_total = ents_hit = short_total = short_ok = script_total = script_hits = 0
    latencies, rows = [], []
    early = late = missing = scored = 0
    for u in result["utterances"]:
        ref = refs.get(u["utterance_id"])
        if ref is None or ref.status == "dropped":
            continue
        rt, ht = normalise(ref.text), normalise(u["text"])
        al = align(rt, ht)
        alignments.append(al)
        b = bucket(ref)
        by_bucket.setdefault(b, []).append(al)
        scored += 1
        for e in entities_of(ref, [t for t in rt if t != MASK], keywords):
            ents_total += 1
            ents_hit += _contains(ht, e)
        if 0 < al.ref_words <= SHORT_MAX_WORDS:
            short_total += 1
            short_ok += al.errors == 0
        ok = script_ok(ref.text, u["text"])
        if ok is not None:
            script_total += 1
            script_hits += ok
        if u.get("latency_ms") is not None:
            latencies.append(u["latency_ms"])
        early += bool(u.get("early_cut"))
        late += bool(u.get("late"))
        missing += bool(u.get("missing"))
        rows.append((u, ref, rt, al, b))
    calls = result.get("calls", [])
    measured = result.get("latency_measured", True)
    return {
        "label": result["label"], "vendor": result["vendor"],
        "role": result.get("role", "candidate"),
        "utterances": scored,
        "wer": corpus_wer(alignments),
        "wer_by_bucket": {k: {"wer": corpus_wer(v), "utterances": len(v)}
                          for k, v in by_bucket.items()},
        "entities": _share(ents_hit, ents_total), "entities_n": ents_total,
        "short_replies": _share(short_ok, short_total), "short_n": short_total,
        "script_match": _share(script_hits, script_total), "script_n": script_total,
        "latency_measured": measured,
        "time_to_final_ms": {f"p{p}": (percentile(latencies, p) if measured else None)
                             for p in (10, 50, 90, 99)},
        "early_cutoffs": _share(early, scored), "late_finals": _share(late, scored),
        "missing_finals": _share(missing, scored),
        "vendor_errors": sum(1 for c in calls if c.get("error_kind") == "vendor"),
        "client_hangups": sum(1 for c in calls if c.get("error_kind") == "client_hangup"),
        "calls": len(calls),
        "unassigned_finals": result.get("unassigned_finals", 0),
        "_rows": rows,
    }


_DIGIT_RUN = re.compile(r"\d(?:[\d \-]*\d)?")


def mask_digits(text: str) -> str:
    """Runs of nine or more digits (account and phone numbers, even spaced) keep only their
    first and last two digits."""
    def hide(m: re.Match) -> str:
        run = m.group(0)
        digits = [i for i, c in enumerate(run) if c.isdigit()]
        if len(digits) < 9:
            return run
        keep = set(digits[:2] + digits[-2:])
        return "".join(c if (i in keep or not c.isdigit()) else "•" for i, c in enumerate(run))
    return _DIGIT_RUN.sub(hide, text)


def largest_errors(scores: list[dict], limit: int = 10) -> list[dict]:
    per_utt: dict[str, dict] = {}
    for s in scores:
        for u, ref, rt, al, _b in s["_rows"]:
            entry = per_utt.setdefault(u["utterance_id"], {"u": u, "ref": ref, "rt": rt,
                                                            "by": {}})
            entry["by"][s["label"]] = al
    ranked = sorted(per_utt.values(), key=lambda e: (-max(a.errors for a in e["by"].values()),
                                                     -sum(a.errors for a in e["by"].values()),
                                                     e["u"]["utterance_id"]))
    out = []
    for e in ranked[:limit]:
        worst = max(e["by"].values(), key=lambda a: a.errors)
        if worst.errors == 0:
            break
        # Reference positions of the worst vendor's longest error run, one word of context.
        pos, run, best, start = 0, [], None, None
        for op, r, _h in worst.ops:
            if op != OK and start is None:
                start = pos
            if op == OK and start is not None:
                run.append((start, pos))
                start = None
            if r is not None:
                pos += 1
        if start is not None:
            run.append((start, max(pos, start + 1)))
        best = max(run, key=lambda ab: ab[1] - ab[0]) if run else (0, pos)
        a, b = max(0, best[0] - 1), min(len(e["rt"]), max(best[1], best[0] + 1) + 1)
        out.append({
            "utterance_id": e["u"]["utterance_id"], "call_id": e["u"]["call_id"],
            "at": e["u"]["start"], "end": e["u"]["end"],
            "kind": e["ref"].kind, "audio": e["ref"].audio,
            "said": mask_digits(e["ref"].text),
            "reference": mask_digits(" ".join(e["rt"][a:b])),
            "hyps": {label: mask_digits(hyp_window(al, a, b)) for label, al in e["by"].items()},
        })
    return out


def score_all(results: list[dict], refs: list[Reference], keywords: list[str]) -> dict:
    by_id = {r.utterance_id: r for r in refs}
    scores = [score_vendor(r, by_id, keywords) for r in results]
    errors = largest_errors(scores)
    for s in scores:
        s.pop("_rows")
    return {"vendors": scores, "largest_errors": errors}
