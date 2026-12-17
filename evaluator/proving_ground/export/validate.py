"""``pg export validate``: check an export before any test reads it."""

from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path

from .audio import AudioError, read_wav
from .schema import REQUIRED, SCHEMA_VERSION, SPEAKERS, Turn


@dataclass
class ExportIssue:
    severity: str  # error | warn
    where: str
    message: str

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class ExportSummary:
    calls: int
    caller_turns: int
    agent_turns: int
    stt_ready_calls: int  # calls with a separate caller channel
    sample_rates: dict
    encodings: dict
    issues: list[ExportIssue]

    @property
    def ok(self) -> bool:
        return not any(i.severity == "error" for i in self.issues)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["ok"] = self.ok
        return d


def validate_export(export_dir: Path, check_audio: bool = True) -> ExportSummary:
    export_dir = Path(export_dir)
    issues: list[ExportIssue] = []
    path = export_dir / "turns.jsonl"
    if not path.exists():
        return ExportSummary(0, 0, 0, 0, {}, {},
                             [ExportIssue("error", str(path), "turns.jsonl not found")])
    by_call: dict[str, list[Turn]] = defaultdict(list)
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        where = f"turns.jsonl:{n}"
        try:
            data = json.loads(line)
        except ValueError as exc:
            issues.append(ExportIssue("error", where, f"not JSON: {exc}"))
            continue
        missing = [k for k in REQUIRED if k not in data]
        if missing:
            issues.append(ExportIssue("error", where, f"missing {', '.join(missing)}"))
            continue
        if data["schema"] != SCHEMA_VERSION:
            issues.append(ExportIssue("error", where, f"schema {data['schema']!r}, "
                                                      f"expected {SCHEMA_VERSION!r}"))
        if data["speaker"] not in SPEAKERS:
            issues.append(ExportIssue("error", where, f"speaker must be one of {SPEAKERS}"))
            continue
        try:
            turn = Turn.from_json(data)
        except (ValueError, TypeError) as exc:
            issues.append(ExportIssue("error", where, str(exc)))
            continue
        if turn.end < turn.start:
            issues.append(ExportIssue("error", where, "end is before start"))
        if turn.start < turn.call_started_at:
            issues.append(ExportIssue("error", where, "turn starts before the call"))
        if turn.speaker == "caller" and turn.stt_final_at is not None and \
                turn.stt_final_at < turn.start:
            issues.append(ExportIssue("warn", where, "stt_final_at before speech start"))
        if turn.speaker == "agent" and not turn.tts_vendor:
            issues.append(ExportIssue("warn", where, "agent turn without tts_vendor; label from "
                                                     "the provider object built"))
        if turn.speaker == "caller" and not turn.stt_vendor:
            issues.append(ExportIssue("warn", where, "caller turn without stt_vendor"))
        by_call[turn.call_id].append(turn)

    rates: dict[int, int] = defaultdict(int)
    encodings: dict[str, int] = defaultdict(int)
    stt_ready = 0
    for call_id, turns in sorted(by_call.items()):
        indexes = [t.turn_index for t in turns]
        if len(set(indexes)) != len(indexes):
            issues.append(ExportIssue("error", call_id, "duplicate turn_index"))
        if len({t.call_started_at for t in turns}) > 1:
            issues.append(ExportIssue("error", call_id, "call_started_at differs between turns"))
        ordered = sorted(turns, key=lambda t: t.turn_index)
        if [t.start for t in ordered] != sorted(t.start for t in ordered):
            issues.append(ExportIssue("warn", call_id, "turn_index order differs from time order"))
        if not check_audio:
            continue
        caller = export_dir / "audio" / f"{call_id}.caller.wav"
        mixed = export_dir / "audio" / f"{call_id}.mixed.wav"
        if caller.exists():
            try:
                audio = read_wav(caller)
            except AudioError as exc:
                issues.append(ExportIssue("error", str(caller.name), str(exc)))
                continue
            rates[audio.sample_rate] += 1
            encodings[audio.source_encoding] += 1
            last_end = max(t.end - t.call_started_at for t in turns if t.speaker == "caller") \
                if any(t.speaker == "caller" for t in turns) else 0
            if audio.duration + 0.05 < last_end:
                issues.append(ExportIssue("error", caller.name, f"audio is {audio.duration:.2f}s "
                                          f"but caller turns run to {last_end:.2f}s"))
            else:
                stt_ready += 1
        elif mixed.exists():
            issues.append(ExportIssue("warn", call_id, "only mixed mono audio; skipped for STT "
                                                       "tests (both sides in one channel)"))
        else:
            issues.append(ExportIssue("warn", call_id, "no caller audio; skipped for STT tests"))
    calls = len(by_call)
    caller_turns = sum(1 for ts in by_call.values() for t in ts if t.speaker == "caller")
    agent_turns = sum(1 for ts in by_call.values() for t in ts if t.speaker == "agent")
    return ExportSummary(calls, caller_turns, agent_turns, stt_ready, dict(rates),
                         dict(encodings), issues)
