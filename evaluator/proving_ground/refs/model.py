"""refs.jsonl and refs.meta.json."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

MASK = "<unk>"  # a word the judge could not settle; matches anything, counts for nothing
STATUSES = ("kept", "fixed", "masked", "dropped")
KINDS = ("recorded", "synthetic")


@dataclass
class Reference:
    utterance_id: str  # "<call_id>:<turn_index>" for recorded, "syn:<n>" for synthetic
    text: str
    status: str = "kept"
    kind: str = "recorded"
    language: str | None = None  # hi | en | mixed (by script and words); filled if absent
    entities: list[str] = field(default_factory=list)  # exact answers (synthetic clips)
    audio: str | None = None  # synthetic clips only: path relative to the refs file
    sample_rate: int | None = None

    def to_json(self) -> dict:
        return {k: v for k, v in asdict(self).items() if v not in (None, [], "")}


@dataclass
class RefsMeta:
    teachers: list[str] = field(default_factory=list)  # vendor:model actually used
    judge: str | None = None
    excluded: list[str] = field(default_factory=list)  # teachers and judges left out, and why
    judge_gold_agreement: float | None = None  # share, 0..1, on Murf's gold set
    reduced: bool = False  # fewer teachers than configured
    pipeline_version: str | None = None

    def to_json(self) -> dict:
        return asdict(self)


class RefsError(ValueError):
    pass


def load_refs(path: Path) -> tuple[list[Reference], RefsMeta]:
    path = Path(path)
    refs = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        data = json.loads(line)
        try:
            ref = Reference(**{k: v for k, v in data.items()
                               if k in Reference.__dataclass_fields__})
        except TypeError as exc:
            raise RefsError(f"{path.name}:{n}: {exc}") from None
        if ref.status not in STATUSES:
            raise RefsError(f"{path.name}:{n}: status must be one of {STATUSES}")
        if ref.kind not in KINDS:
            raise RefsError(f"{path.name}:{n}: kind must be one of {KINDS}")
        if ref.kind == "synthetic" and not ref.audio:
            raise RefsError(f"{path.name}:{n}: a synthetic clip needs its audio path")
        refs.append(ref)
    meta_path = path.with_name(path.stem + ".meta.json")
    meta = RefsMeta(**json.loads(meta_path.read_text())) if meta_path.exists() else RefsMeta()
    return refs, meta


def write_refs(path: Path, refs: list[Reference], meta: RefsMeta) -> None:
    path = Path(path)
    path.write_text("".join(json.dumps(r.to_json(), ensure_ascii=False) + "\n" for r in refs),
                    encoding="utf-8")
    path.with_name(path.stem + ".meta.json").write_text(json.dumps(meta.to_json(), indent=2))
