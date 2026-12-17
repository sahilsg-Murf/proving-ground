"""Read the files the live recipes write: scorecards.jsonl (one line per call) and
shadow.jsonl (one line per shadowed turn)."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

REQUIRED = ("call_id", "stage", "tts", "stt", "start", "turns", "vendor_errors",
            "client_hangup", "turn_timings")


class RecordError(ValueError):
    pass


def _lines(path: Path) -> list[dict]:
    out = []
    for i, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), start=1):
        if line.strip():
            try:
                out.append(json.loads(line))
            except ValueError:
                raise RecordError(f"{path}:{i}: not JSON") from None
    return out


def load_scorecards(path: Path) -> list[dict]:
    rows = _lines(path)
    for i, r in enumerate(rows, start=1):
        missing = [k for k in REQUIRED if k not in r]
        if missing:
            raise RecordError(f"{path}: line {i} lacks {', '.join(missing)}")
        r["_start"] = datetime.fromisoformat(r["start"]).timestamp()
    return rows


def load_shadow(path: Path) -> list[dict]:
    rows = _lines(path)
    for i, r in enumerate(rows, start=1):
        for k in ("call_id", "turn", "vendor", "arm", "at"):
            if k not in r:
                raise RecordError(f"{path}: line {i} lacks {k}")
    return rows


def stack(r: dict) -> str:
    return f"{r['tts'].get('vendor')}+{r['stt'].get('vendor')}"
