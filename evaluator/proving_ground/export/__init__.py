"""The export contract: turns.jsonl plus one WAV file per call side.

    <export>/turns.jsonl            one JSON object per turn
    <export>/audio/<call_id>.caller.wav
    <export>/audio/<call_id>.agent.wav
    <export>/audio/<call_id>.mixed.wav   (only when sides are not split; skipped by STT tests)

Each turn line carries absolute timestamps (ISO 8601 with a UTC offset, or epoch seconds),
so offsets into the WAV files are ``start - call_started_at``.
"""

from .schema import SCHEMA_VERSION, Turn, load_turns
from .validate import ExportIssue, validate_export

__all__ = ["SCHEMA_VERSION", "Turn", "load_turns", "ExportIssue", "validate_export"]
