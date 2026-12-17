"""``proving-ground.toml``: facts about the agent that code cannot show, and the
candidate settings the coding agent proposes. Holds no keys.

    [agent]
    name = "collections-hi-en"
    customer = "Lending Co."
    line = "mulaw/8000"            # detected from a telephony serializer when absent
    languages = ["hi", "en"]       # detected from prompts when absent
    regions = ["ap-south-1"]
    peak_concurrent_calls = 142
    deployed_branch = "production"
    tts_text_script = "devanagari"  # a team decision: text is transliterated before TTS

    [accounts.murf]
    concurrency = 200

    [[candidates]]
    arm = "tts"
    vendor = "murf"
    service = "pipecat_murf_tts.MurfTTSService"
    [candidates.args]
    voice_id = "hi-IN-ayushi"
    "params.model" = "falcon-2.1"
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from ..catalog import Catalog
from .model import FieldValue, Location, ServiceConfig

PLAN_FILE = "proving-ground.toml"


@dataclass
class Plan:
    agent: dict = field(default_factory=dict)
    accounts: dict = field(default_factory=dict)
    candidates: list[dict] = field(default_factory=list)
    path: str | None = None
    sim: dict = field(default_factory=dict)  # [sim] pure_tools, allow_hosts
    gates: dict = field(default_factory=dict)  # [gates] overrides of live.gates.DEFAULTS

    @property
    def line(self) -> tuple[str, int] | None:
        value = self.agent.get("line")
        if not value:
            return None
        enc, _, rate = str(value).partition("/")
        return enc.strip().lower(), int(rate)


class PlanError(ValueError):
    pass


def load_plan(root: Path, path: Path | None = None) -> Plan:
    path = path or root / PLAN_FILE
    if not path.exists():
        return Plan()
    try:
        data = tomllib.loads(path.read_text())
    except tomllib.TOMLDecodeError as exc:
        raise PlanError(f"{path}: {exc}") from None
    return Plan(
        agent=data.get("agent", {}),
        accounts=data.get("accounts", {}),
        candidates=list(data.get("candidates", [])),
        path=str(path),
        sim=data.get("sim", {}),
        gates=data.get("gates", {}),
    )


def candidate_services(plan: Plan, catalog: Catalog) -> list[ServiceConfig]:
    out = []
    for i, cand in enumerate(plan.candidates, start=1):
        arm, vendor = cand.get("arm"), cand.get("vendor")
        spec = catalog.spec(arm, vendor)
        if spec is None:
            raise PlanError(f"candidate {i}: no check data for {arm}/{vendor}")
        args = {str(k): v for k, v in (cand.get("args") or {}).items()}
        service = cand.get("service")
        fields: dict[str, FieldValue] = {}
        if service:
            binding = catalog.match(service)
            if binding is None or binding.vendor != vendor or binding.arm != arm:
                raise PlanError(f"candidate {i}: {service} is not a known {vendor} {arm} class")
            for canonical, paths in binding.fields.items():
                for p in paths:
                    if p in args:
                        fields[canonical] = FieldValue(value=args[p], raw=repr(args[p]))
                        break
            transport, framework, key = binding.transport, binding.framework, binding.key
        else:
            transport = cand.get("transport", "websocket")
            framework, key = "plan", f"plan:{vendor}"
            fields = {k: FieldValue(value=v, raw=repr(v)) for k, v in args.items()}
        concurrency = cand.get("account_concurrency")
        if concurrency is None:
            concurrency = (plan.accounts.get(spec.provider) or {}).get("concurrency")
        out.append(ServiceConfig(
            id=f"{arm}:{vendor}:plan:{i}",
            arm=arm, vendor=vendor, binding=key, framework=framework, transport=transport,
            fields=fields, source="plan", role="candidate",
            location=Location(plan.path or PLAN_FILE, 0),
            account_concurrency=concurrency,
        ))
    return out
