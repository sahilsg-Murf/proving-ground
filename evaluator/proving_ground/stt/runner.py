"""Stream each call's caller channel to a streaming STT, at recorded speed.

The runner owns the clock. It sends 20 ms chunks paced to the recording, tells the
service where speech starts and stops (oracle VAD from the export's turn times, so
every vendor is finalised at the same moments), then sends a short tail of silence
and closes. Finals are timed on the audio clock: seconds since the call started.

Errors are split: a connection we closed ourselves (client hang-up: cancelled, broken
pipe, 499) is never counted as a vendor error.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Protocol

from ..export.audio import read_wav
from ..export.schema import Turn
from ..redact import scrub

CHUNK_S = 0.02
EARLY_SLACK = 0.25  # a final this far before speech end counts as a cut-off
LATE_FINAL_S = 2.0


Emit = Callable[..., None]


class Session(Protocol):
    async def start(self, emit: Emit) -> None: ...
    async def audio(self, chunk: bytes, t: float) -> None: ...
    async def speech(self, started: bool, t: float) -> None: ...
    async def close(self) -> None: ...


class Adapter(Protocol):
    label: str
    vendor: str
    real_time: bool  # True when finals are timed by the wall clock (a real service)

    def session(self, call_id: str, sample_rate: int) -> Session: ...


class ClientHangup(Exception):
    """We ended the stream (time limit, cancel). Not the vendor's fault."""


@dataclass
class Final:
    t: float
    text: str


@dataclass
class CallRun:
    call_id: str
    finals: list[Final] = field(default_factory=list)
    interims: int = 0
    error: str | None = None
    error_kind: str | None = None  # vendor | client_hangup
    close_code: int | None = None

    def to_json(self) -> dict:
        return asdict(self)


_HANGUP_TYPES = (BrokenPipeError, ConnectionResetError, ClientHangup)


def classify_error(exc: BaseException) -> tuple[str, int | None]:
    code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    if isinstance(exc, (*_HANGUP_TYPES, asyncio.CancelledError)) or code == 499:
        return "client_hangup", code
    return "vendor", code if isinstance(code, int) else None


async def stream_call(adapter: Adapter, call_id: str, pcm16: bytes, sample_rate: int,
                      caller_turns: list[Turn], speed: float = 1.0, vad: str = "oracle",
                      tail_s: float = 2.0, max_s: float | None = None) -> CallRun:
    loop = asyncio.get_running_loop()
    run = CallRun(call_id)
    position = 0.0
    t0 = loop.time()

    def clock() -> float:
        return (loop.time() - t0) * speed if speed > 0 else position

    def emit(kind: str, text: str = "", t: float | None = None, error: str | None = None,
             code: int | None = None) -> None:
        if error:
            error = scrub(error)  # SDK messages can echo a URL or header with the key
        if kind == "final" and text.strip():
            run.finals.append(Final(round(clock() if t is None else t, 3), text.strip()))
        elif kind == "interim":
            run.interims += 1
        elif kind == "error" and run.error is None:
            run.error, run.error_kind, run.close_code = error or "error", "vendor", code
        elif kind == "hangup" and run.error is None:
            run.error, run.error_kind, run.close_code = error or "closed", "client_hangup", code

    marks: list[tuple[float, bool]] = []
    if vad == "oracle":
        for turn in caller_turns:
            marks += [(turn.offset, True), (turn.end - turn.call_started_at, False)]
        marks.sort()
    bytes_per_chunk = int(sample_rate * CHUNK_S) * 2
    silence = b"\0" * bytes_per_chunk
    n_audio = (len(pcm16) + bytes_per_chunk - 1) // bytes_per_chunk
    n_total = n_audio + int(tail_s / CHUNK_S)
    session = adapter.session(call_id, sample_rate)
    try:
        await session.start(emit)
        for k in range(n_total):
            position = k * CHUNK_S
            if max_s is not None and position >= max_s:
                raise ClientHangup(f"stopped at the {max_s:.0f}s limit")
            while marks and marks[0][0] <= position:
                _, started = marks.pop(0)
                await session.speech(started, position)
            chunk = pcm16[k * bytes_per_chunk:(k + 1) * bytes_per_chunk] if k < n_audio \
                else silence
            if len(chunk) < bytes_per_chunk:
                chunk += b"\0" * (bytes_per_chunk - len(chunk))
            await session.audio(chunk, position)
            if speed > 0:
                delay = t0 + (position + CHUNK_S) / speed - loop.time()
                if delay > 0:
                    await asyncio.sleep(delay)
        position = n_total * CHUNK_S
        for _, started in marks:
            await session.speech(started, position)
        await session.close()
    except Exception as exc:  # noqa: BLE001 - every failure is recorded, none is fatal
        kind, code = classify_error(exc)
        emit("hangup" if kind == "client_hangup" else "error", error=f"{type(exc).__name__}: "
             f"{str(exc)[:200]}", code=code)
        with contextlib.suppress(Exception):
            await session.close()
    return run


@dataclass
class UtteranceHyp:
    utterance_id: str
    call_id: str
    text: str
    start: float
    end: float
    finals: list[Final]
    latency_ms: float | None  # last final after speech end, minus speech end
    early_cut: bool
    missing: bool
    late: bool

    def to_json(self) -> dict:
        d = asdict(self)
        d["finals"] = [asdict(f) for f in self.finals]
        return d


def assign_finals(caller_turns: list[Turn], finals: list[Final]) -> tuple[list[UtteranceHyp], int]:
    """Give each final to the utterance being spoken (or just finished) when it arrived."""
    turns = sorted(caller_turns, key=lambda t: t.start)
    spans = [(t.offset, t.end - t.call_started_at) for t in turns]
    owned: list[list[Final]] = [[] for _ in turns]
    unassigned = 0
    for f in sorted(finals, key=lambda f: f.t):
        k = None
        for i, (s, _) in enumerate(spans):
            if s - EARLY_SLACK <= f.t:
                k = i
        if k is None:
            unassigned += 1
            continue
        # A late final for the previous utterance landing just after the next one starts.
        if k > 0 and f.t < spans[k][0] + 0.3 and not any(
                g.t >= spans[k - 1][1] - EARLY_SLACK for g in owned[k - 1]):
            k -= 1
        owned[k].append(f)
    out = []
    for turn, (s, e), fs in zip(turns, spans, owned, strict=True):
        covering = [f for f in fs if f.t >= e - EARLY_SLACK]
        latency = max(0.0, max(f.t for f in covering) - e) * 1000 if covering else None
        out.append(UtteranceHyp(
            utterance_id=turn.extra.get("ref_id", turn.utterance_id), call_id=turn.call_id,
            text=" ".join(f.text for f in fs), start=round(s, 3), end=round(e, 3), finals=fs,
            latency_ms=round(latency, 1) if latency is not None else None,
            early_cut=any(f.t < e - EARLY_SLACK for f in fs),
            missing=not fs, late=latency is not None and latency > LATE_FINAL_S * 1000))
    return out, unassigned


@dataclass
class Job:
    call_id: str
    wav: Path
    turns: list[Turn]  # caller turns only


def export_jobs(export_dir: Path, turns: list[Turn]) -> list[Job]:
    by_call: dict[str, list[Turn]] = {}
    for t in turns:
        if t.speaker == "caller":
            by_call.setdefault(t.call_id, []).append(t)
    jobs = []
    for call_id in sorted(by_call):
        wav = Path(export_dir) / "audio" / f"{call_id}.caller.wav"
        if wav.exists():
            jobs.append(Job(call_id, wav, by_call[call_id]))
    return jobs


async def run_vendor(adapter: Adapter, jobs: list[Job], concurrency: int = 4,
                     speed: float = 1.0, vad: str = "oracle", tail_s: float = 2.0,
                     on_call: Callable[[CallRun], None] | None = None) -> dict:
    sem = asyncio.Semaphore(max(1, concurrency))

    async def one(job: Job) -> CallRun:
        audio = read_wav(job.wav)
        async with sem:
            run = await stream_call(adapter, job.call_id, audio.pcm16, audio.sample_rate,
                                    job.turns, speed=speed, vad=vad, tail_s=tail_s)
        if on_call:
            on_call(run)
        return run

    runs = await asyncio.gather(*(one(j) for j in jobs))
    utterances, unassigned = [], 0
    for job, run in zip(jobs, runs, strict=True):
        hyps, extra = assign_finals(job.turns, run.finals)
        utterances += hyps
        unassigned += extra
    return {
        "label": adapter.label, "vendor": adapter.vendor,
        "latency_measured": adapter.real_time is False or speed == 1.0,
        "speed": speed, "vad": vad,
        "calls": [r.to_json() for r in runs],
        "utterances": [u.to_json() for u in utterances],
        "unassigned_finals": unassigned,
    }


def write_hyps(path: Path, result: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, ensure_ascii=False, indent=1))
