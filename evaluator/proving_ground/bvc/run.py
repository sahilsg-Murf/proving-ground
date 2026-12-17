"""Stage 3 orchestration: noisy subset, each filter, then each STT arm (N1 to N4).

Two kinds of filter:
- standalone filters that run on the agent before VAD and every STT (plan arms with
  arm = "bvc", e.g. a Pipecat audio filter). They change what VAD and every STT hear.
- filters inside an STT service, switched on by a flag (bvc YAML ``stt_flag``). They
  apply to that STT only and run after VAD, so they do not change false interruptions.
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, replace
from pathlib import Path

from ..catalog import Catalog
from ..export.audio import read_wav, write_wav
from ..export.schema import load_turns
from ..refs.model import Reference, RefsMeta
from ..refs.pipeline import check_refs
from ..setup.plan import Plan
from ..stt.metrics import percentile, score_vendor
from ..stt.run import Arm, StageError
from ..stt.runner import Job, export_jobs, run_vendor
from .dsp import VadParams, estimate_delay_s, frame_rms, vad_starts
from .filters import FilterTiming, GateFilter, NoFilter, PipecatFilter, run_filter
from .noisy import noisiest, profile


@dataclass
class FilterArm:
    key: str  # none | vendor
    label: str
    kind: str  # none | standalone | inside_stt
    runs_on: str
    service: str | None = None
    args: dict | None = None
    stt_vendor: str | None = None  # inside_stt: the STT that carries the flag
    flag_path: str | None = None


def plan_filters(plan: Plan, catalog: Catalog, stt_arms: list[Arm]) -> tuple[list[FilterArm],
                                                                              list[str]]:
    filters = [FilterArm("none", "None (today)", "none", "—")]
    notes = []
    agent = plan.agent
    if agent.get("frontend_noise_cancellation"):
        notes.append("Frontend noise cancellation is on, so no standalone filter was stacked "
                     "on top of it.")
    else:
        notes.append("Frontend noise cancellation is off on this stack, so no filter was "
                     "stacked on another.")
    for cand in plan.candidates:
        if cand.get("arm") != "bvc":
            continue
        spec = catalog.spec("bvc", cand.get("vendor"))
        if spec is None:
            raise StageError(f"no check data for bvc/{cand.get('vendor')}")
        if spec.get("stt_flag"):
            continue  # listed for completeness; built below from the STT arm
        if agent.get("frontend_noise_cancellation"):
            continue
        filters.append(FilterArm(spec.vendor, cand.get("label") or spec.display, "standalone",
                                 spec.get("runs_on", "agent CPU"), cand.get("service"),
                                 dict(cand.get("args") or {})))
    for spec in catalog.by_arm("bvc"):
        flag = spec.get("stt_flag")
        if not flag:
            continue
        for arm in stt_arms:
            if catalog.spec("stt", arm.vendor).provider != spec.provider or not arm.service:
                continue
            binding = catalog.match(arm.service)
            paths = (binding.fields.get(flag) if binding else None) or []
            if not paths:
                continue
            if agent.get("diarization") and spec.get("no_diarization"):
                notes.append(f"{spec.display} was not tested: it cannot run with diarization, "
                             "which this agent uses.")
                continue
            filters.append(FilterArm(spec.vendor, f"{spec.display} (inside {_short(arm.label)})",
                                     "inside_stt", spec.get("runs_on", f"{spec.provider} cloud"),
                                     stt_vendor=arm.vendor, flag_path=paths[0]))
    inside = [catalog.spec("bvc", f.key) for f in filters if f.kind == "inside_stt"]
    blocked = sorted({spec.display for spec in inside if spec.get("no_diarization")})
    if blocked and not agent.get("diarization"):
        notes.insert(0, f"Diarization stays off: {', '.join(blocked)} cannot run with it.")
    return filters, notes


def _short(label: str) -> str:
    words = label.replace(" (incumbent)", "").split()
    return " ".join(words[1:]) if len(words) > 1 else label


def build_filter(f: FilterArm, replay: bool):
    if f.kind == "none":
        return NoFilter()
    if replay:
        return GateFilter(f.key, f.label, int((f.args or {}).get("replay_gate", 1500)),
                          runs_on=f.runs_on)
    from ..stt.adapters.pipecat import build_kwargs, import_object

    cls = import_object(f.service)
    return PipecatFilter(f.key, f.label, cls(**build_kwargs(f.args or {}, {}, cls)),
                         runs_on=f.runs_on)


def false_interruptions(job: Job, agent_spans, pcm16: bytes, rate: int,
                        params: VadParams) -> int:
    """VAD starts while the agent talks that no real caller turn explains."""
    starts = vad_starts(frame_rms(pcm16, rate), params)
    real = [t.offset for t in job.turns]
    n = 0
    for s in starts:
        if any(a <= s < b for a, b in agent_spans) and not any(
                abs(s - (r + params.start_s)) <= 0.3 for r in real):
            n += 1
    return n


def run_stage3(export_dir: Path, refs: list[Reference], meta: RefsMeta, stt_arms: list[Arm],
               filters: list[FilterArm], make_stt, out_dir: Path, *, share: float = 0.2,
               speed: float = 1.0, concurrency: int = 4, vad: str = "oracle",
               replay: bool = False, compare_stt: str | None = None,
               notes: list[str] | None = None, context: dict | None = None,
               vad_params: VadParams | None = None) -> dict:
    turns = load_turns(export_dir)
    problems = check_refs(refs, meta, turns, {a.vendor for a in stt_arms})
    if problems:
        raise StageError("references unfit for this run: " + "; ".join(problems))
    jobs = export_jobs(export_dir, turns)
    if not jobs:
        raise StageError("no call has a separate caller channel; Stage 3 needs one")
    agent_spans = {}
    for t in turns:
        if t.speaker == "agent":
            agent_spans.setdefault(t.call_id, []).append((t.offset, t.end - t.call_started_at))
    profiles = [profile(j, agent_spans.get(j.call_id, [])) for j in jobs]
    chosen = {p.call_id for p in noisiest(profiles, share)}
    noisy_jobs = [j for j in jobs if j.call_id in chosen]
    out_dir = Path(out_dir)
    params = vad_params or VadParams()
    by_id = {r.utterance_id: r for r in refs}

    filtered: dict[str, list[Job]] = {}
    timing: dict[str, FilterTiming] = {}
    fi: dict[str, int] = {}
    delay: dict[str, float] = {}
    for f in filters:
        if f.kind == "inside_stt":
            continue
        flt = build_filter(f, replay)
        timing[f.key] = FilterTiming()
        fi[f.key] = 0
        filtered[f.key] = []
        for job in noisy_jobs:
            audio = read_wav(job.wav)
            pcm = asyncio.run(run_filter(flt, audio.pcm16, audio.sample_rate, timing[f.key]))
            path = out_dir / "bvc" / "audio" / f.key / f"{job.call_id}.caller.wav"
            path.parent.mkdir(parents=True, exist_ok=True)
            write_wav(path, pcm, audio.sample_rate)
            filtered[f.key].append(Job(job.call_id, path, job.turns))
            fi[f.key] += false_interruptions(job, agent_spans.get(job.call_id, []), pcm,
                                             audio.sample_rate, params)
            if f.key not in delay and f.kind == "standalone":
                a = frame_rms(audio.pcm16, audio.sample_rate, 0.005)
                b = frame_rms(pcm, audio.sample_rate, 0.005)
                delay[f.key] = estimate_delay_s(a, b)

    results: dict[tuple[str, str], dict] = {}

    async def run_all():
        tasks, keys = [], []
        for arm in stt_arms:
            for f in filters:
                if f.kind == "inside_stt":
                    if f.stt_vendor != arm.vendor:
                        continue
                    variant = replace(arm, args={**arm.args, f.flag_path: True})
                    adapter = make_stt(variant, f.key)
                    jobs_f = filtered["none"]
                else:
                    adapter = make_stt(arm, f.key)
                    jobs_f = filtered[f.key]
                keys.append((arm.vendor, f.key))
                tasks.append(run_vendor(adapter, jobs_f, concurrency=concurrency, speed=speed,
                                        vad=vad))
        for key, res in zip(keys, await asyncio.gather(*tasks), strict=True):
            results[key] = res

    asyncio.run(run_all())
    scores = {k: score_vendor(v, by_id, []) for k, v in results.items()}
    for s in scores.values():
        s.pop("_rows")

    n_calls = len(noisy_jobs)
    matrix = []
    for arm in stt_arms:
        row = {"stt": arm.label, "vendor": arm.vendor, "cells": {}}
        for f in filters:
            s = scores.get((arm.vendor, f.key))
            row["cells"][f.key] = None if s is None else s["wer"]
        matrix.append(row)
    compare = compare_stt or next((f.stt_vendor for f in filters if f.kind == "inside_stt"),
                                  stt_arms[0].vendor)
    compared = []
    base = scores.get((compare, "none"))
    for f in filters:
        s = scores.get((compare, f.key))
        if s is None:
            continue
        t = timing.get(f.key)
        if f.kind == "inside_stt":
            on, off = s["time_to_final_ms"]["p50"], (base or {}).get("time_to_final_ms",
                                                                     {}).get("p50")
            added = (on - off) if on is not None and off is not None else None
            fints = fi.get("none")
            cpu = None
        elif f.kind == "standalone":
            added = (percentile(t.frame_ms, 50) or 0) + delay.get(f.key, 0) * 1000
            fints, cpu = fi[f.key], t.cpu_share
        else:
            added, fints, cpu = None, fi["none"], None
        compared.append({
            "key": f.key, "label": f.label, "kind": f.kind, "runs_on": f.runs_on,
            "wer": s["wer"], "early_cutoffs": s["early_cutoffs"],
            "false_interruptions_per_10": fints * 10 / n_calls if n_calls else None,
            "added_latency_ms": added, "cpu_share": cpu,
        })
    summary = {
        "stage": "bvc", "context": context or {},
        "settings": {"speed": speed, "vad": vad, "share": share, "replay": replay,
                     "vad_threshold_db": params.threshold_db},
        "noisy_calls": [p.to_json() for p in sorted(profiles, key=lambda p: -p.score)
                        if p.call_id in chosen],
        "calls_profiled": len(profiles),
        "compare_stt": next(a.label for a in stt_arms if a.vendor == compare),
        "filters": [{"key": f.key, "label": f.label, "kind": f.kind} for f in filters],
        "compared": compared, "matrix": matrix, "notes": notes or [],
        "scores": {f"{k[0]}|{k[1]}": v for k, v in scores.items()},
    }
    (out_dir / "bvc.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2))
    return summary
