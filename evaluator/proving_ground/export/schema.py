"""One line of turns.jsonl."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path

SCHEMA_VERSION = "proving-ground/turns@1"
SPEAKERS = ("caller", "agent")

# Required on every line.
REQUIRED = ("schema", "call_id", "turn_index", "speaker", "call_started_at", "start", "end")


def parse_ts(value) -> float:
    """ISO 8601 with an offset, or epoch seconds, to epoch seconds."""
    if isinstance(value, int | float) and not isinstance(value, bool):
        return float(value)
    if isinstance(value, str):
        text = value.strip().replace("Z", "+00:00")
        dt = datetime.fromisoformat(text)
        if dt.tzinfo is None:
            raise ValueError(f"timestamp without a UTC offset: {value!r}")
        return dt.timestamp()
    raise ValueError(f"not a timestamp: {value!r}")


def format_ts(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, UTC).isoformat(timespec="milliseconds")


@dataclass
class Turn:
    call_id: str
    turn_index: int
    speaker: str
    call_started_at: float
    start: float  # caller: speech start; agent: first audio out
    end: float  # caller: speech end; agent: last audio out
    text: str = ""  # agent: text sent to TTS; caller: the production STT final (not a reference)
    language: str | None = None
    # Vendor and voice actually used for this turn (label from the provider object built).
    stt_vendor: str | None = None
    stt_model: str | None = None
    tts_vendor: str | None = None
    tts_model: str | None = None
    tts_voice: str | None = None
    # Absolute timings, where the framework records them.
    stt_final_at: float | None = None
    llm_first_token_at: float | None = None
    tts_first_audio_at: float | None = None
    extra: dict = field(default_factory=dict)

    @property
    def offset(self) -> float:
        """Seconds from call start to this turn's start, i.e. the position in the WAV."""
        return self.start - self.call_started_at

    @property
    def utterance_id(self) -> str:
        return f"{self.call_id}:{self.turn_index}"

    def to_json(self) -> dict:
        d = {"schema": SCHEMA_VERSION, **asdict(self)}
        for key in ("call_started_at", "start", "end", "stt_final_at", "llm_first_token_at",
                    "tts_first_audio_at"):
            if d[key] is not None:
                d[key] = format_ts(d[key])
        if not d["extra"]:
            d.pop("extra")
        return {k: v for k, v in d.items() if v is not None}

    @classmethod
    def from_json(cls, data: dict) -> Turn:
        kwargs = {}
        for name in cls.__dataclass_fields__:
            if name in data:
                kwargs[name] = data[name]
        for key in ("call_started_at", "start", "end", "stt_final_at", "llm_first_token_at",
                    "tts_first_audio_at"):
            if kwargs.get(key) is not None:
                kwargs[key] = parse_ts(kwargs[key])
        kwargs["turn_index"] = int(kwargs["turn_index"])
        return cls(**kwargs)


def load_turns(export_dir: Path) -> list[Turn]:
    path = Path(export_dir) / "turns.jsonl"
    turns = []
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                turns.append(Turn.from_json(json.loads(line)))
    return turns
