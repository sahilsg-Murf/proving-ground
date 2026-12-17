"""Plain data passed between the scanner, the check engine and the reports."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

PASS, FAIL, DECIDE, NA, UNKNOWN, FIXED = "pass", "fail", "decide", "na", "unknown", "fixed"


@dataclass
class FieldValue:
    """A parameter as written in code or in the plan."""

    value: Any = None
    raw: str = ""
    resolved: bool = True
    env: str | None = None  # read from this environment variable (value = its default)
    config_path: tuple[str, ...] | None = None  # read from config["a"]["b"]

    def to_dict(self) -> dict:
        d = asdict(self)
        if d["config_path"] is not None:
            d["config_path"] = list(d["config_path"])
        return d


@dataclass
class Location:
    file: str
    line: int
    function: str | None = None

    def __str__(self) -> str:
        return f"{self.file}:{self.line}"


@dataclass
class ServiceConfig:
    """One STT, TTS or noise-filter service, found in code or listed in the plan."""

    id: str
    arm: str
    vendor: str
    binding: str  # module.Class, or "endpoint:<url>" for a hand-written client
    framework: str  # pipecat | livekit | custom | plan
    transport: str  # websocket | rest | batch | local
    fields: dict[str, FieldValue] = field(default_factory=dict)
    location: Location | None = None
    source: str = "code"  # code | plan
    role: str = "primary"  # primary | fallback | amd | candidate | unreachable
    per_turn: bool = False
    per_turn_in: str | None = None
    wrapped_by: str | None = None
    variant: str | None = None
    account_concurrency: int | None = None
    notes: list[str] = field(default_factory=list)

    def field(self, name: str) -> FieldValue | None:
        return self.fields.get(name)

    def explicit(self, name: str) -> bool:
        return name in self.fields

    def to_dict(self) -> dict:
        d = asdict(self)
        d["fields"] = {k: v.to_dict() for k, v in self.fields.items()}
        return d


@dataclass
class Finding:
    """A repo-level observation from Stage 0 (not tied to one candidate)."""

    code: str
    severity: str  # fail | decide | warn | info
    title: str
    detail: str = ""
    locations: list[Location] = field(default_factory=list)
    fix: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class CheckResult:
    check: str
    service: str
    status: str
    note: str = ""
    fix: str = ""
    was: str = ""  # for status "fixed": what the previous run found

    def to_dict(self) -> dict:
        return asdict(self)
