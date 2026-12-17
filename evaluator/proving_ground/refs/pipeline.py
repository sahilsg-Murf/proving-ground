"""Wrap the internal reference pipeline and enforce its rules.

The internal scripts run as an external command (``--cmd`` or ``PG_REFS_CMD``). It gets
a JSON job on stdin and must write refs.jsonl and refs.meta.json:

    {"utterances": [{"utterance_id", "audio", "start", "end", "sample_rate"}],
     "teachers": ["azure:mai-transcribe", "google:gemini"], "judge": "google:gemini",
     "out": "<dir>/refs.jsonl"}

This module decides which teachers and judge may take part: a model whose vendor is a
candidate (or incumbent) in the run never teaches or judges in that run.
"""

from __future__ import annotations

import json
import os
import shlex
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from ..export.schema import Turn
from .model import RefsError, RefsMeta, load_refs


def vendor_of(model_id: str) -> str:
    return model_id.split(":", 1)[0].strip().lower()


@dataclass
class TeacherPlan:
    teachers: list[str]
    judge: str | None
    excluded: list[str] = field(default_factory=list)
    reduced: bool = False

    @property
    def usable(self) -> bool:
        return bool(self.teachers) and self.judge is not None


def plan_teachers(teachers: list[str], judge: str | None, tested_vendors: set[str],
                  judge_fallbacks: list[str] | None = None) -> TeacherPlan:
    tested = {v.lower() for v in tested_vendors}
    used, excluded = [], []
    for t in teachers:
        if vendor_of(t) in tested:
            excluded.append(f"{t} (teacher; {vendor_of(t)} is tested in this run)")
        else:
            used.append(t)
    chosen_judge = None
    for j in [judge, *(judge_fallbacks or [])]:
        if not j:
            continue
        if vendor_of(j) in tested:
            excluded.append(f"{j} (judge; {vendor_of(j)} is tested in this run)")
            continue
        chosen_judge = j
        break
    return TeacherPlan(used, chosen_judge, excluded, reduced=len(used) < len(teachers))


def build_job(turns: list[Turn], export_dir: Path, plan: TeacherPlan, out: Path) -> dict:
    utterances = []
    for t in turns:
        if t.speaker != "caller":
            continue
        wav = Path(export_dir) / "audio" / f"{t.call_id}.caller.wav"
        if not wav.exists():
            continue  # mixed or missing audio: skipped for STT tests
        utterances.append({"utterance_id": t.utterance_id, "audio": str(wav),
                           "start": round(t.offset, 3), "end": round(t.end - t.call_started_at, 3),
                           "language": t.language})
    return {"utterances": utterances, "teachers": plan.teachers, "judge": plan.judge,
            "out": str(out)}


def run_pipeline(job: dict, plan: TeacherPlan, cmd: str | None = None, timeout: int = 86400):
    cmd = cmd or os.environ.get("PG_REFS_CMD")
    if not cmd:
        raise RefsError("no reference pipeline: pass --cmd or set PG_REFS_CMD to the internal "
                        "pipeline's command")
    if not plan.usable:
        raise RefsError("no teacher or judge is left once tested vendors are excluded: "
                        + "; ".join(plan.excluded))
    proc = subprocess.run(shlex.split(cmd), input=json.dumps(job), text=True,
                          capture_output=True, timeout=timeout, check=False)
    if proc.returncode != 0:
        raise RefsError(f"reference pipeline failed ({proc.returncode}): "
                        f"{proc.stderr.strip()[-500:]}")
    out = Path(job["out"])
    refs, meta = load_refs(out)
    # The wrapper, not the pipeline, has the last word on who took part.
    meta.excluded = sorted(set(meta.excluded) | set(plan.excluded))
    meta.reduced = meta.reduced or plan.reduced
    bad = [t for t in meta.teachers + ([meta.judge] if meta.judge else [])
           if t not in plan.teachers + [plan.judge]]
    if bad:
        raise RefsError(f"the pipeline used models outside the plan: {', '.join(bad)}")
    out.with_name(out.stem + ".meta.json").write_text(json.dumps(meta.to_json(), indent=2))
    return refs, meta


def check_refs(refs, meta: RefsMeta, turns: list[Turn], tested_vendors: set[str]) -> list[str]:
    """Problems that make a reference set unfit for this run."""
    problems = []
    tested = {v.lower() for v in tested_vendors}
    for model in meta.teachers + ([meta.judge] if meta.judge else []):
        if vendor_of(model) in tested:
            problems.append(f"{model} built these references, but {vendor_of(model)} is tested "
                            "in this run; rebuild without it")
    caller_ids = {t.utterance_id for t in turns if t.speaker == "caller"}
    unknown = [r.utterance_id for r in refs if r.kind == "recorded"
               and r.utterance_id not in caller_ids]
    if unknown:
        problems.append(f"{len(unknown)} references match no caller turn "
                        f"(e.g. {unknown[0]})")
    if not meta.teachers:
        problems.append("refs.meta.json names no teachers")
    return problems
