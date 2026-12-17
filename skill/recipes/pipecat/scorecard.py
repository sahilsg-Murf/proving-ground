"""One scorecard line per call, written when the call ends. Copy into the agent repo.

    card = Scorecard(call_id, stage="canary-25", route={"key": "pg_tts", "vendor": vendor})
    card.services(tts={"vendor": tts_vendor, "model": tts_model, "voice": voice},
                  stt={"vendor": stt_vendor, "model": stt_model})
    card.turn(caller_end=..., stt_final=..., llm_first_token=..., tts_first_audio=...,
              caller_text="...", endpoint_ms=..., bvc_ms=..., transport_ms=...)
    card.error("tts", exc)            # a vendor error, or a client hang-up
    card.event("Barge-in, stop 84 ms")
    card.finish("scorecards.jsonl", completed=True, outcome="promise_to_pay")

Times are epoch seconds from the timing observer. Voice-to-voice is measured directly
(caller's last word to the agent's first audio), never summed from the components.
Client hang-ups (499, broken pipe, reset by the caller's side) are never vendor errors.
No key, price or audio is written.
"""

from __future__ import annotations

import json
import statistics
import time
from datetime import datetime, timedelta, timezone

COMPONENTS = ("stt", "llm", "tts")
LIMIT_CODES = {429, 1008, 4029}


def is_client_hangup(exc_or_status) -> bool:
    if isinstance(exc_or_status, int):
        return exc_or_status == 499
    return isinstance(exc_or_status, BrokenPipeError | ConnectionResetError) or \
        getattr(exc_or_status, "status", None) == 499


def _ms(a, b):
    return round((b - a) * 1000) if a is not None and b is not None else None


class Scorecard:
    def __init__(self, call_id: str, stage: str, route: dict | None = None,
                 started_at: float | None = None, tz_minutes: int = 330,
                 agent_version: str | None = None):
        self.call_id, self.stage, self.route = call_id, stage, route or {}
        self.agent_version = agent_version
        self.started_at = started_at or time.time()
        self.tz = timezone(timedelta(minutes=tz_minutes))
        self.tts: dict = {}
        self.stt: dict = {}
        self.turns: list[dict] = []
        self.vendor_errors = dict.fromkeys(COMPONENTS, 0)
        self.close_codes: list[int] = []
        self.client_hangup = False
        self.fallbacks = 0
        self.failed_turns = 0
        self._events: list[str] = []

    def services(self, tts: dict | None = None, stt: dict | None = None) -> None:
        self.tts, self.stt = tts or {}, stt or {}

    def turn(self, *, start: float, caller_end: float | None = None,
             stt_final: float | None = None, llm_first_token: float | None = None,
             tts_first_audio: float | None = None, caller_text: str | None = None,
             endpoint_ms=None, bvc_ms=None, transport_ms=None, shadow: bool = False) -> None:
        self.turns.append({
            "t": datetime.fromtimestamp(start, self.tz).isoformat(timespec="milliseconds"),
            "caller": caller_text, "endpoint_ms": endpoint_ms, "bvc_ms": bvc_ms,
            "stt_final_ms": _ms(caller_end, stt_final),
            "llm_first_token_ms": _ms(stt_final, llm_first_token),
            "tts_first_audio_ms": _ms(llm_first_token, tts_first_audio),
            "transport_ms": transport_ms, "v2v_ms": _ms(caller_end, tts_first_audio),
            "events": self._events, "shadow": shadow})
        self._events = []

    def event(self, text: str) -> None:
        (self.turns[-1]["events"] if self.turns else self._events).append(text)

    def error(self, component: str, exc, failed_turn: bool = True, fallback: bool = False):
        if is_client_hangup(exc):
            self.client_hangup = True
            return
        self.vendor_errors[component] = self.vendor_errors.get(component, 0) + 1
        code = getattr(exc, "code", None) or getattr(exc, "status", None)
        if isinstance(code, int) and code in LIMIT_CODES:
            self.close_codes.append(code)
        if fallback:
            self.fallbacks += 1
        elif failed_turn:
            self.failed_turns += 1

    def record(self, completed: bool | None = None, outcome: str | None = None,
               repeats: int = 0, ended_at: float | None = None) -> dict:
        v2v = [t["v2v_ms"] for t in self.turns if t["v2v_ms"] is not None]
        return {
            "call_id": self.call_id, "stage": self.stage, "route": self.route,
            "agent_version": self.agent_version,
            "tts": self.tts, "stt": self.stt,
            "start": datetime.fromtimestamp(self.started_at, self.tz)
            .isoformat(timespec="milliseconds"),
            "duration_s": round((ended_at or time.time()) - self.started_at, 1),
            "turns": len(self.turns),
            "v2v_p50_ms": round(statistics.median(v2v)) if v2v else None,
            "vendor_errors": self.vendor_errors, "close_codes": self.close_codes,
            "failed_turns": self.failed_turns, "client_hangup": self.client_hangup,
            "fallbacks": self.fallbacks,
            "interruptions": sum(1 for t in self.turns for e in t["events"]
                                 if e.lower().startswith("barge-in")),
            "repeats": repeats, "completed": completed, "outcome": outcome,
            "turn_timings": self.turns}

    def finish(self, path: str, **kw) -> dict:
        rec = self.record(**kw)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False, separators=(",", ":")) + "\n")
        return rec
