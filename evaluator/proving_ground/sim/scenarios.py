"""Scenario drafts from exported calls (Appendix D steps 3 and 4).

The builder picks source calls that match the team's call mix (language, barge-ins,
length), assigns personas, and cuts recorded caller turns for a share of scenarios so the
STT hears real voices. Goals and success criteria are left for the agent to write from
each call's hints and for the team to approve: a scenario is runnable only when every
field is filled and ``approved`` is true. Everything is seeded, so the same export and
seed give the same file.
"""

from __future__ import annotations

import random
import re
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from pathlib import Path

import yaml

from ..export.audio import read_wav, write_wav
from ..export.schema import Turn, load_turns
from ..stt.metrics import mask_digits
from .line import LINE_RATE, line_filter

PERSONAS = {
    "calm": "Speaks clearly and patiently, answers what is asked.",
    "fast": "Speaks quickly and gives several details in one breath.",
    "noisy": "Calls from a busy street; background voices and traffic.",
    "accented": "Strong regional accent; drops some consonants.",
    "code_mixing": "Switches between Hindi and English inside sentences.",
    "interrupting": "Talks over the agent and changes their mind mid-answer.",
}
HARD = {"fast", "noisy", "accented", "code_mixing", "interrupting"}
TODO = "TODO"
_DEVA = re.compile(r"[\u0900-\u097F]")
_LATIN = re.compile(r"[A-Za-z]")


@dataclass
class Scenario:
    id: str
    language: str
    persona_kind: str
    persona: str
    goal: str = TODO
    success: str = TODO
    expected_outcome: str = TODO
    source_call: str | None = None
    hints: dict = field(default_factory=dict)
    recorded_turns: list[dict] = field(default_factory=list)  # [{text, audio}]
    approved: bool = False

    @property
    def hard(self) -> bool:
        return self.persona_kind in HARD

    def to_json(self) -> dict:
        d = asdict(self)
        if not d["recorded_turns"]:
            d.pop("recorded_turns")
        return d


def call_language(turns: list[Turn]) -> str:
    """The caller's language: the call mix is about who calls, not how the agent answers."""
    turns = [t for t in turns if t.speaker == "caller"] or turns
    text = " ".join(t.text for t in turns)
    langs = Counter(t.language for t in turns if t.language)
    if langs:
        top = langs.most_common(1)[0][0]
        return "mixed" if top in ("mixed", "hi-en") else top
    deva, latin = bool(_DEVA.search(text)), bool(_LATIN.search(text))
    return "mixed" if deva and latin else "hi" if deva else "en"


def barge_ins(turns: list[Turn]) -> int:
    n, last_agent_end = 0, None
    for t in sorted(turns, key=lambda t: t.start):
        if t.speaker == "agent":
            last_agent_end = t.end
        elif last_agent_end is not None and t.start < last_agent_end:
            n += 1
    return n


def _allocate(counts: dict, n: int) -> dict:
    """Largest-remainder share of n across strata, proportional to their sizes."""
    total = sum(counts.values())
    raw = {k: n * v / total for k, v in counts.items()}
    out = {k: int(r) for k, r in raw.items()}
    for k in sorted(raw, key=lambda k: (-(raw[k] - out[k]), str(k)))[: n - sum(out.values())]:
        out[k] += 1
    return out


def draft(export_dir: Path, n: int = 60, seed: int = 7,
          recorded_share: float = 0.3, refs: dict[str, str] | None = None) -> list[Scenario]:
    """Draft n scenarios from an export. ``refs`` maps utterance id to reference text
    (from the machine reference pipeline); without it, recorded turns carry the production
    STT text and are marked so."""
    rng = random.Random(seed)  # noqa: S311 - seeded so drafts are reproducible
    calls: dict[str, list[Turn]] = defaultdict(list)
    for t in load_turns(Path(export_dir)):
        calls[t.call_id].append(t)
    strata: dict[tuple, list[str]] = defaultdict(list)
    for cid in sorted(calls):
        ts = calls[cid]
        if not any(t.speaker == "caller" for t in ts):
            continue
        strata[(call_language(ts), barge_ins(ts) > 0)].append(cid)
    if not strata:
        return []
    quota = _allocate({k: len(v) for k, v in strata.items()}, n)
    picked: list[tuple[str, tuple]] = []
    for key in sorted(strata, key=str):
        pool = strata[key]
        for i in range(quota[key]):  # cycle the pool when it has fewer calls than slots
            if i % len(pool) == 0:
                order = rng.sample(pool, len(pool))
            picked.append((order[i % len(pool)], key))
    rng.shuffle(picked)
    n_rec = round(len(picked) * recorded_share)
    plain = ["calm", "fast", "noisy", "accented"]
    out = []
    for i, (cid, (lang, barged)) in enumerate(picked, start=1):
        ts = sorted(calls[cid], key=lambda t: t.turn_index)
        kind = "interrupting" if barged else "code_mixing" if lang == "mixed" else \
            plain[rng.randrange(len(plain))]
        callers = [t for t in ts if t.speaker == "caller" and t.text.strip()]
        agents = [t for t in ts if t.speaker == "agent" and t.text.strip()]
        sid = f"s-{i:03d}"
        sc = Scenario(sid, lang, kind, PERSONAS[kind], source_call=cid, hints={
            "first_caller_turn": mask_digits(callers[0].text) if callers else "",
            "last_agent_turn": mask_digits(agents[-1].text) if agents else "",
            "caller_turns": len(callers)})
        if i <= n_rec:
            sc.recorded_turns = _cut(callers, sid, refs)
        out.append(sc)
    return out


def _cut(callers: list[Turn], sid: str, refs: dict | None) -> list[dict]:
    return [{"utterance_id": t.utterance_id, "text": (refs or {}).get(t.utterance_id, t.text),
             "text_source": "reference" if refs and t.utterance_id in refs else "production_stt",
             "offset": round(t.offset, 3), "end": round(t.end - t.call_started_at, 3),
             "audio": f"audio/{sid}/{k}.wav"} for k, t in enumerate(callers)]


def cut_audio(export_dir: Path, scenarios: list[Scenario], out_dir: Path) -> int:
    """Write each recorded caller turn as an 8 kHz line-filtered clip under out_dir."""
    n = 0
    for sc in scenarios:
        if not sc.recorded_turns:
            continue
        src = Path(export_dir) / "audio" / f"{sc.source_call}.caller.wav"
        if not src.exists():
            continue
        a = read_wav(src)
        for turn in sc.recorded_turns:
            lo, hi = int(turn["offset"] * a.sample_rate) * 2, int(turn["end"] * a.sample_rate) * 2
            path = Path(out_dir) / turn["audio"]
            path.parent.mkdir(parents=True, exist_ok=True)
            write_wav(path, line_filter(a.pcm16[lo:hi], a.sample_rate), LINE_RATE, "pcm")
            n += 1
    return n


def write(path: Path, scenarios: list[Scenario], seed: int, source: str) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    doc = {"seed": seed, "source_export": source, "personas": PERSONAS,
           "scenarios": [s.to_json() for s in scenarios]}
    Path(path).write_text(yaml.safe_dump(doc, allow_unicode=True, sort_keys=False, width=100),
                          encoding="utf-8")


def load(path: Path) -> list[Scenario]:
    doc = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    return [Scenario(**s) for s in doc.get("scenarios", [])]


def check(scenarios: list[Scenario], root: Path) -> list[str]:
    """Problems that stop a run: unwritten fields, unapproved scenarios, missing clips."""
    problems = []
    ids = Counter(s.id for s in scenarios)
    for s in scenarios:
        if ids[s.id] > 1:
            problems.append(f"{s.id}: duplicate id")
        for f in ("goal", "success", "expected_outcome"):
            if not str(getattr(s, f)).strip() or getattr(s, f) == TODO:
                problems.append(f"{s.id}: {f} is not written")
        if s.persona_kind not in PERSONAS:
            problems.append(f"{s.id}: unknown persona kind {s.persona_kind}")
        if not s.approved:
            problems.append(f"{s.id}: not approved by the team")
        for t in s.recorded_turns:
            if not (Path(root) / t["audio"]).exists():
                problems.append(f"{s.id}: missing clip {t['audio']}")
    return problems
