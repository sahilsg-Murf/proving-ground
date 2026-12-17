"""A deterministic stand-in for a streaming STT.

It plays back a script of finals on the audio clock, so the runner, the scoring and the
report can be tested end to end without a network or a key. Script lines (JSONL):

    {"call_id": "c-1", "at": 3.42, "text": "haan ji"}
    {"call_id": "c-2", "at": 12.0, "error": "close 1011", "kind": "vendor"}
"""

from __future__ import annotations

import json
from pathlib import Path


class ReplayError(Exception):
    def __init__(self, message: str, code: int | None = None):
        super().__init__(message)
        self.code = code


class _Session:
    def __init__(self, events: list[dict]):
        self.events = sorted(events, key=lambda e: e["at"])
        self.emit = None

    async def start(self, emit) -> None:
        self.emit = emit

    def _flush(self, upto: float) -> None:
        while self.events and self.events[0]["at"] <= upto:
            e = self.events.pop(0)
            if "error" in e:
                if e.get("kind") == "client_hangup":
                    raise BrokenPipeError(e["error"])
                raise ReplayError(e["error"], e.get("code"))
            if e.get("interim"):
                self.emit("interim", e.get("text", ""), t=e["at"])
            else:
                self.emit("final", e.get("text", ""), t=e["at"])

    async def audio(self, chunk: bytes, t: float) -> None:
        self._flush(t)

    async def speech(self, started: bool, t: float) -> None:
        self._flush(t)

    async def close(self) -> None:
        self._flush(float("inf"))


class ReplayAdapter:
    real_time = False

    def __init__(self, script: Path | list[dict], label: str, vendor: str = "replay"):
        if isinstance(script, str | Path):
            lines = Path(script).read_text(encoding="utf-8").splitlines()
            script = [json.loads(x) for x in lines if x.strip()]
        self.script = script
        self.label = label
        self.vendor = vendor

    def session(self, call_id: str, sample_rate: int) -> _Session:
        return _Session([dict(e) for e in self.script if e["call_id"] == call_id])
