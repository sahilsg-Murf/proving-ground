"""What each vendor is asked to say: mined terms (T1), a fixed number and date set (T2),
and whole agent turns (skipped or added words).

Terms are mined from the text the agent actually sent to TTS: the most frequent names,
brands, acronyms, amounts, dates, numbers and code-mixed words. Each is spoken inside
the shortest agent turn that contains it, so the vendor hears it in context.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path

from ..export.schema import Turn


@dataclass
class Item:
    id: str
    kind: str  # term | fixed | turn
    category: str  # amount | date | number | acronym | name | code_mixed | ordinal | turn
    term: str  # what the judge should listen for
    text: str  # what the vendor is sent
    count: int = 1
    source: str | None = None  # utterance id for turns

    def to_json(self) -> dict:
        return {k: v for k, v in asdict(self).items() if v is not None}


_MONTHS = ("jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec|january|february|march|"
           "april|june|july|august|september|october|november|december")
_HI_MONTHS = "जनवरी|फ़रवरी|फरवरी|मार्च|अप्रैल|मई|जून|जुलाई|अगस्त|सितंबर|अक्टूबर|नवंबर|दिसंबर"
PATTERNS = [
    ("amount", re.compile(r"(?:₹|\bRs\.?\s?|\bINR\s?)\s?[\d०-९][\d०-९,]*(?:\.\d+)?"
                          r"|\b\d[\d,.]*\s?(?:lakh|lac|crore|hazaar|hazar|thousand|लाख|करोड़|हज़ार)",
                          re.I)),
    ("date", re.compile(rf"\b\d{{1,2}}(?:st|nd|rd|th)?\s(?:{_MONTHS})\b(?:\s\d{{4}})?"
                        rf"|\b(?:{_MONTHS})\s\d{{1,2}}(?:st|nd|rd|th)?\b"
                        rf"|\b\d{{1,2}}/\d{{1,2}}(?:/\d{{2,4}})?\b"
                        rf"|\d{{1,2}}\s(?:{_HI_MONTHS})", re.I)),
    ("number", re.compile(r"(?<![\d,])\d(?:[\d -]{4,}\d)(?![\d,])")),
    ("ordinal", re.compile(r"\b\d{1,3}(?:st|nd|rd|th)\b", re.I)),
    ("acronym", re.compile(r"\b[A-Z]{2,6}s?\b")),
]
_NAME = re.compile(r"\b[A-Z][a-z]+(?:\s[A-Z][a-z]+)*\b")
_LATIN = re.compile(r"[A-Za-z][A-Za-z'-]+")
_DEVA_WORD = re.compile(r"[\u0900-\u097F]+")
_STOP = set("""The This That These Those Your You Yes No Okay Ok Please Thank Thanks Hello Hi Sir
Madam Maam Mr Mrs Ms Dear Good Morning Evening Afternoon Sorry We I It Is Are Our My Can
Could Would Should Will May Let Do Does Did Have Has Had When What Why How Where Which Who
And Or But If So Also Just Now Today Tomorrow Kal Aaj Aap Aapka Aapki Aapke Main Hum Haan
Ji Theek Bilkul Namaste Dhanyavaad Shukriya""".split())  # noqa: SIM905


def _carrier(term: str, texts: list[str]) -> str:
    holding = [t for t in texts if term in t]
    best = min(holding, key=len) if holding else term
    words = best.split()
    if len(words) <= 25:
        return best
    idx = next((i for i, w in enumerate(words) if term.split()[0] in w), 0)
    return " ".join(words[max(0, idx - 6): idx + 7])


def mine_terms(texts: list[str], limit: int = 500) -> list[Item]:
    counts: Counter = Counter()
    category: dict[str, str] = {}
    for text in texts:
        taken: list[tuple[int, int]] = []
        for cat, rx in PATTERNS:
            for m in rx.finditer(text):
                if any(a < m.end() and m.start() < b for a, b in taken):
                    continue
                term = m.group(0).strip()
                taken.append((m.start(), m.end()))
                counts[term] += 1
                category.setdefault(term, cat)
        deva = bool(_DEVA_WORD.search(text))
        for m in _NAME.finditer(text):
            words = [w for w in m.group(0).split() if w not in _STOP]
            if not words or any(a < m.end() and m.start() < b for a, b in taken):
                continue
            at_start = m.start() == 0 or text[:m.start()].rstrip()[-1:] in ".!?।"
            sentence_start = at_start and words[0] == m.group(0).split()[0]
            if sentence_start and len(words) == 1 and not deva:
                continue
            term = " ".join(words)
            counts[term] += 1
            category.setdefault(term, "name")
        if deva:  # Latin words inside Devanagari text are code-mixed
            for m in _LATIN.finditer(text):
                term = m.group(0)
                if any(a <= m.start() < b for a, b in taken) or term in category:
                    continue
                counts[term] += 1
                category.setdefault(term, "code_mixed")
    ranked = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:limit]
    return [Item(f"t-{i:04d}", "term", category[term], term, _carrier(term, texts), n)
            for i, (term, n) in enumerate(ranked, start=1)]


# T2: fixed number and date reading. Synthetic sentences with known answers.
FIXED = {
    "devanagari": [
        ("amount", "₹1,25,000", "आपकी EMI ₹1,25,000 है।"),
        ("amount", "₹2,40,000", "कुल बकाया ₹2,40,000 है।"),
        ("amount", "₹45,500", "आज ₹45,500 जमा करें।"),
        ("amount", "₹1,00,00,000", "लोन की राशि ₹1,00,00,000 है।"),
        ("amount", "₹999.50", "शुल्क ₹999.50 है।"),
        ("number", "98765 43210", "हमारा नंबर 98765 43210 है।"),
        ("date", "15 मार्च 2026", "अगली किस्त 15 मार्च 2026 को है।"),
        ("date", "31/12/2025", "आखिरी तारीख 31/12/2025 है।"),
        ("ordinal", "3rd", "यह आपकी 3rd किस्त है।"),
    ],
    "latin": [
        ("amount", "₹1,25,000", "Aapki EMI ₹1,25,000 hai."),
        ("amount", "₹2,40,000", "Kul bakaya ₹2,40,000 hai."),
        ("amount", "₹45,500", "Aaj ₹45,500 jama karein."),
        ("amount", "₹1,00,00,000", "Loan ki rashi ₹1,00,00,000 hai."),
        ("amount", "₹999.50", "Shulk ₹999.50 hai."),
        ("number", "98765 43210", "Hamara number 98765 43210 hai."),
        ("date", "15 March 2026", "Agli kisht 15 March 2026 ko hai."),
        ("date", "31/12/2025", "Aakhri tareekh 31/12/2025 hai."),
        ("ordinal", "3rd", "Yeh aapki 3rd kisht hai."),
    ],
    "english": [
        ("amount", "₹1,25,000", "Your EMI is ₹1,25,000."),
        ("amount", "₹12,345.50", "The amount due is ₹12,345.50."),
        ("number", "1800 123 4567", "Call us on 1800 123 4567."),
        ("date", "1st April", "The next payment is due on 1st April."),
        ("date", "March 15", "Your statement was generated on March 15."),
        ("ordinal", "21st", "This is your 21st payment."),
    ],
}


def fixed_items(scripts: list[str], english: bool = True) -> list[Item]:
    rows = []
    for s in scripts:
        rows += FIXED.get(s, [])
    if english:
        rows += FIXED["english"]
    return [Item(f"f-{i:04d}", "fixed", cat, term, text)
            for i, (cat, term, text) in enumerate(rows, start=1)]


def turn_items(turns: list[Turn], calls: int = 100, limit: int = 300) -> list[Item]:
    picked_calls = sorted({t.call_id for t in turns if t.speaker == "agent"})[:calls]
    out = []
    for t in sorted(turns, key=lambda t: (t.call_id, t.turn_index)):
        if t.speaker == "agent" and t.call_id in picked_calls and t.text.strip():
            out.append(Item(f"u-{len(out) + 1:04d}", "turn", "turn", t.text, t.text,
                            source=t.utterance_id))
            if len(out) >= limit:
                break
    return out


def write_items(path: Path, items: list[Item]) -> None:
    Path(path).write_text("".join(json.dumps(i.to_json(), ensure_ascii=False) + "\n"
                                  for i in items), encoding="utf-8")


def load_items(path: Path) -> list[Item]:
    return [Item(**json.loads(x)) for x in Path(path).read_text(encoding="utf-8").splitlines()
            if x.strip()]
