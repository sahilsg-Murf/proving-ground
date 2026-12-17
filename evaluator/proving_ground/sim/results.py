"""One record per simulated call, whatever ran it.

Pipecat Evals writes ``results.jsonl`` (one record per run); its records are read as is.
Other runners (LiveKit Agent Simulations, Coval, Cekura) are mapped by their recipe into
the common format below. Voice-to-voice latency and barge-in recovery come from the
export the copy writes during the run (the same timing observer as Stage 2), so every
runner is timed the same way.

Common format, one JSON object per line::

    {"copy": "leaders", "scenario": "s-001", "run": 1, "completed": true,
     "ended_by": "end_call", "error": null, "messages": [{"role": "assistant",
     "content": "..."}], "recording": "path/to.wav"}
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from ..export.schema import load_turns

BROKEN_ENDINGS = {"error", "silence", "max_duration"}
REPAIR = re.compile(
    r"\b(sorry|pardon|could you (please )?repeat|say that again|didn'?t (catch|get) that|"
    r"dobara|phir se|samajh nahi)\b|फिर से|दोबारा|समझ नहीं", re.I)


@dataclass
class CallResult:
    copy: str
    scenario: str
    run: int
    completed: bool | None  # None: no verdict (the run broke first)
    ended_by: str = "end_call"
    error: str | None = None
    messages: list[dict] = field(default_factory=list)
    recording: str | None = None

    @property
    def broken(self) -> bool:
        return self.error is not None or self.ended_by in BROKEN_ENDINGS

    @property
    def repair_turns(self) -> int:
        return sum(1 for m in self.messages if m.get("role") == "assistant"
                   and REPAIR.search(str(m.get("content", ""))))

    @property
    def agent_text(self) -> str:
        return " ".join(str(m.get("content", "")) for m in self.messages
                        if m.get("role") == "assistant")


def _file(path: Path) -> Path:
    path = Path(path)
    if path.is_dir():
        found = sorted(path.rglob("results.jsonl"))
        if not found:
            raise FileNotFoundError(f"no results.jsonl under {path}")
        path = found[-1]  # the latest timestamped run
    return path


def _rows(path: Path) -> list[dict]:
    return [json.loads(x) for x in _file(path).read_text(encoding="utf-8").splitlines()
            if x.strip()]


def _recording(value: str | None, results: Path) -> str | None:
    """A relative recording path is read against the results file's folder."""
    if not value or Path(value).is_absolute():
        return value
    near = _file(results).parent / value
    return str(near) if near.exists() else value


def from_pipecat(path: Path, copy: str) -> list[CallResult]:
    """Records of ``pipecat eval suite``: ``name`` is the manifest entry (the copy) and
    ``scenario`` is ``<file>/<scenario>``. A results file holding several copies is split."""
    out = []
    rows = _rows(path)
    if len({r.get("name") for r in rows}) > 1:
        rows = [r for r in rows if r.get("name") == copy]
    for r in rows:
        name = str(r.get("scenario") or r.get("name") or "").split("/")[-1]
        sim = r.get("kind") == "simulation"
        error = r.get("error")
        if sim:
            ended = r.get("ended_by") or "error"
            completed = None if error or ended in BROKEN_ENDINGS else bool(r.get("succeeded"))
        else:  # a scripted scenario (recorded caller audio): passed is its verdict
            ended = "error" if error else "end_call"
            completed = None if error else bool(r.get("passed"))
        out.append(CallResult(copy, name, int(r.get("attempt") or 1), completed, ended, error,
                              r.get("messages") or [],
                              _recording((r.get("artifacts") or {}).get("recording"), path)))
    return out


def from_common(path: Path, copy: str | None = None) -> list[CallResult]:
    out = []
    for r in _rows(path):
        out.append(CallResult(copy or r["copy"], r["scenario"], int(r.get("run", 1)),
                              r.get("completed"), r.get("ended_by", "end_call"),
                              r.get("error"), r.get("messages") or [],
                              _recording(r.get("recording"), path)))
    return out


def load(path: Path, copy: str) -> list[CallResult]:
    rows = _rows(path)
    if rows and "kind" in rows[0] and "attempt" in rows[0]:
        return from_pipecat(path, copy)
    return from_common(path, copy)


def timings(export_dir: Path) -> dict:
    """Voice-to-voice latency (caller's last word to the agent's first audio) and recovery
    after barge-in (caller starts over the agent to the agent's audio stopping), in ms."""
    v2v, recovery = [], []
    by_call: dict[str, list] = {}
    for t in load_turns(Path(export_dir)):
        by_call.setdefault(t.call_id, []).append(t)
    for turns in by_call.values():
        turns.sort(key=lambda t: t.start)
        prev = None
        for t in turns:
            if prev is not None and prev.speaker == "caller" and t.speaker == "agent" \
                    and t.start >= prev.end:
                v2v.append(round((t.start - prev.end) * 1000, 1))
            if prev is not None and prev.speaker == "agent" and t.speaker == "caller" \
                    and t.start < prev.end:
                recovery.append(round((prev.end - t.start) * 1000, 1))
            prev = t
    return {"v2v_ms": v2v, "barge_in_recovery_ms": recovery}


def read_escapes(path: Path | None) -> list[dict]:
    """Lines the network guard wrote: a connection a simulated call tried to open to a host
    outside the allow-list."""
    if path is None or not Path(path).exists():
        return []
    return [json.loads(x) for x in Path(path).read_text().splitlines() if x.strip()]
