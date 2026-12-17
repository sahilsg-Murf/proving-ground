"""Write a ``pipecat eval suite`` manifest and scenario files for two copies of the agent.

A scenario with recorded caller turns becomes a scripted scenario whose turns play the
line-filtered clips (``audio:``); the rest become simulations, where a persona LLM plays
the caller and speaks through the simulator voice, line-filtered by the
``sim_voice.line_filtered`` recipe. Each copy is one manifest entry, named after the copy,
and every scenario runs ``runs`` times on each with the same seed order.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import yaml

from .scenarios import Scenario


class SuiteError(Exception):
    pass


def vendor_of(cfg: dict) -> str:
    """The vendor behind a speech or judge block: its service name, else the factory's
    configured ``vendor`` key, else the factory module's first word."""
    if cfg.get("vendor"):
        return str(cfg["vendor"]).lower()
    if cfg.get("service"):
        return str(cfg["service"]).lower()
    inner = cfg.get("inner") or {}
    if inner:
        return vendor_of(inner)
    return str(cfg.get("factory", "")).split(".")[0].lower()


def write_suite(scenarios: list[Scenario], copies: dict[str, str], out_dir: Path, *,
                tested_vendors: set[str], voice: dict, judge: dict, runs: int = 3,
                concurrency: int = 2, line_filter: bool = True, clips_root: Path | None = None,
                max_turns: int = 20) -> Path:
    """Returns the manifest path. Refuses a simulator voice or judge from a tested vendor."""
    for role, cfg in (("simulator voice", voice), ("judge", judge.get("eval") or judge)):
        v = vendor_of(cfg)
        if v in tested_vendors:
            raise SuiteError(f"the {role} is from {v}, a vendor under test; pick one outside "
                             "the test so no candidate hears its own voice or grades itself")
    out_dir = Path(out_dir)
    sdir = out_dir / "scenarios"
    if sdir.exists():
        shutil.rmtree(sdir)
    sdir.mkdir(parents=True)
    speech = ({"factory": "sim_voice.line_filtered", "inner": voice} if line_filter
              else dict(voice))
    user = {"modality": "audio", "speech": speech}
    judge_block = {"modality": "audio", **judge}
    names = []
    for s in scenarios:
        if s.recorded_turns:
            turns = []
            for k, t in enumerate(s.recorded_turns):
                src = Path(clips_root or out_dir) / t["audio"]
                dst = sdir / t["audio"]
                if src.exists():
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(src, dst)
                turn = {"user": t["text"], "audio": t["audio"]}
                if k == len(s.recorded_turns) - 1:
                    turn["expect"] = [{"event": "response", "eval": s.success}]
                turns.append(turn)
            entry = {"name": s.id, "turns": turns, "stop_on_failure": False}
            body = {"name": s.id, "user": {"modality": "audio"}, "judge": judge_block,
                    "scenarios": [entry]}
        else:
            entry = {"name": s.id, "persona": f"{s.persona} Language: {s.language}.",
                     "goal": s.goal, "success": s.success, "max_turns": max_turns,
                     "runs": 1}
            body = {"name": s.id, "user": user, "judge": judge_block, "scenarios": [entry]}
        (sdir / f"{s.id}.yaml").write_text(
            yaml.safe_dump(body, allow_unicode=True, sort_keys=False, width=100),
            encoding="utf-8")
        names.append(s.id)
    manifest = {
        "concurrency": concurrency, "repeat": runs, "runs_dir": "runs", "record": True,
        "scenarios_dir": "scenarios",
        "spawn": "{python} {bot} --port {port}",
        "suite": [{"bot": str(Path(bot).resolve()), "name": name, "scenarios": names}
                  for name, bot in copies.items()],
    }
    path = out_dir / "manifest.yaml"
    path.write_text(yaml.safe_dump(manifest, sort_keys=False, width=100), encoding="utf-8")
    return path
