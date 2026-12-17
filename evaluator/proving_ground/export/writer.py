"""A dependency-free writer for the timing pull request (PR 1).

Customer code copies or imports this. It records turns with absolute timestamps and the
vendor and voice actually built, and appends one line per turn to turns.jsonl.

    writer = TurnWriter("exports/", call_id=call_id)
    writer.caller_turn(start=t0, end=t1, text=final_text, stt_vendor="deepgram",
                       stt_model="nova-3", stt_final_at=t2, language="hi")
    writer.agent_turn(start=t3, end=t4, text=spoken, tts_vendor=..., tts_voice=...)
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

from .schema import Turn


class TurnWriter:
    _lock = threading.Lock()

    def __init__(self, export_dir: str | Path, call_id: str, call_started_at: float | None = None):
        self.dir = Path(export_dir)
        self.call_id = call_id
        self.call_started_at = call_started_at if call_started_at is not None else time.time()
        self._index = 0
        (self.dir / "audio").mkdir(parents=True, exist_ok=True)

    def audio_path(self, side: str) -> Path:
        return self.dir / "audio" / f"{self.call_id}.{side}.wav"

    def _write(self, turn: Turn) -> Turn:
        line = json.dumps(turn.to_json(), ensure_ascii=False)
        with self._lock, (self.dir / "turns.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")
        self._index += 1
        return turn

    def caller_turn(self, *, start: float, end: float, text: str = "", **fields) -> Turn:
        return self._write(Turn(self.call_id, self._index, "caller", self.call_started_at,
                                start, end, text, **fields))

    def agent_turn(self, *, start: float, end: float, text: str = "", **fields) -> Turn:
        return self._write(Turn(self.call_id, self._index, "agent", self.call_started_at,
                                start, end, text, **fields))
