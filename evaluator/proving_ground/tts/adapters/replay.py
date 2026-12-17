"""A deterministic stand-in for a streaming TTS, on a virtual clock.

Script (JSON): {"first_audio_ms": 120 or [80, 120, ...], "first_audio_by_text":
{"<exact text>": 300}, "stop_ms": 40, "chars_per_s": 15, "errors": {"<exact text>":
{"error": "close 1011", "code": 1011} or {"error": "...", "kind": "client_hangup"}}}.
Audio is a quiet tone whose length follows the text. Which latency a text gets depends
only on the text, so runs are reproducible in any order.
"""

from __future__ import annotations

import json
import math
import struct
import zlib
from pathlib import Path


class ReplayTTSError(Exception):
    def __init__(self, message: str, code: int | None = None):
        super().__init__(message)
        self.code = code


class _Session:
    def __init__(self, adapter: ReplayTTSAdapter, rate: int):
        self.a, self.rate, self.emit = adapter, rate, None
        self.text_buf, self.first_t, self.audio_t = [], None, None
        self.cut = None

    async def start(self, emit) -> None:
        self.emit = emit

    async def text(self, token: str, t: float) -> None:
        if self.first_t is None:
            self.first_t = t
        self.text_buf.append(token)

    async def end(self, t: float) -> None:
        text = "".join(self.text_buf).strip()
        err = self.a.errors.get(text)
        if err:
            if err.get("kind") == "client_hangup":
                raise BrokenPipeError(err["error"])
            raise ReplayTTSError(err["error"], err.get("code"))
        lat = self.a.by_text.get(text, self.a.first_audio_ms)
        if isinstance(lat, list):
            lat = lat[zlib.crc32(text.encode()) % len(lat)]
        self.audio_t = (self.first_t or 0.0) + lat / 1000
        self.duration = max(0.2, len(text) / self.a.chars_per_s)

    def first_audio_t(self) -> float:
        return self.audio_t or 0.0

    async def interrupt(self, t: float) -> None:
        self.cut = t + self.a.stop_ms / 1000

    async def close(self) -> None:
        if self.audio_t is None:
            return
        step = int(self.rate * 0.02)
        frame = struct.pack(f"<{step}h", *(int(2000 * math.sin(2 * math.pi * 220 * i / self.rate))
                                           for i in range(step)))
        n = int(self.duration / 0.02)
        for k in range(n):
            t = self.audio_t + k * 0.02
            if self.cut is not None and t > self.cut:
                break
            self.emit("audio", frame, self.rate, t=round(t, 4))


class ReplayTTSAdapter:
    real_time = False

    def __init__(self, script: Path | dict, label: str, vendor: str):
        data = json.loads(Path(script).read_text()) if isinstance(script, str | Path) else script
        self.first_audio_ms = data.get("first_audio_ms", 150)
        self.by_text = data.get("first_audio_by_text", {})
        self.stop_ms = data.get("stop_ms", 50)
        self.chars_per_s = data.get("chars_per_s", 15)
        self.errors = data.get("errors", {})
        self.label, self.vendor = label, vendor

    def session(self, sample_rate: int) -> _Session:
        return _Session(self, sample_rate)
