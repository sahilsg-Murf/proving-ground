"""Stage 2 orchestration: pick the arms, guard the rules, stream, score."""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from pathlib import Path

from ..catalog import Catalog
from ..export.audio import read_wav, write_wav
from ..export.schema import Turn, load_turns
from ..refs.model import Reference, RefsMeta
from ..refs.pipeline import check_refs
from ..setup.plan import Plan
from .metrics import score_all
from .runner import Job, export_jobs, run_vendor

SYNTHETIC_START = 1_700_000_000.0  # any fixed epoch; synthetic clips have no real call


class StageError(Exception):
    pass


@dataclass
class Arm:
    label: str
    vendor: str
    provider: str
    role: str  # candidate | incumbent
    service: str | None
    args: dict
    nested: dict
    service_id: str | None = None  # id in setup.json


def plan_arms(plan: Plan, catalog: Catalog, kind: str = "stt") -> list[Arm]:
    arms = []
    for i, cand in enumerate(plan.candidates, start=1):
        if cand.get("arm") != kind:
            continue
        vendor = cand.get("vendor")
        spec = catalog.spec(kind, vendor)
        if spec is None:
            raise StageError(f"candidate {i}: no check data for {kind}/{vendor}")
        args = {str(k): v for k, v in (cand.get("args") or {}).items()}
        binding = catalog.match(cand["service"]) if cand.get("service") else None
        nested = dict(binding.nested) if binding else {}
        model = next((args[k] for k in ("model", "params.model", "live_options.model")
                      if k in args), None)
        role = cand.get("role", "candidate")
        label = cand.get("label") or " ".join(x for x in (spec.display, model) if x)
        if role == "incumbent" and "incumbent" not in label:
            label += " (incumbent)"
        arms.append(Arm(label, vendor, spec.provider, role, cand.get("service"), args, nested,
                        f"{kind}:{vendor}:plan:{i}"))
    return arms


def setup_gate(arms: list[Arm], setup_json: Path | None, accept_open: bool,
               kind: str = "stt") -> list[str]:
    """Open setup failures for these arms. The stage refuses to run on them by default."""
    if setup_json is None or not Path(setup_json).exists():
        return [] if accept_open else ["no setup.json: run `pg setup check --out pg-out` first, "
                                       "or pass --accept-open-setup"]
    data = json.loads(Path(setup_json).read_text())
    problems = []
    ids = {a.service_id for a in arms}
    for r in data.get("results", []):
        if r["service"] in ids and r["status"] == "fail" and r["check"].startswith(f"{kind}."):
            problems.append(f"{r['service']}: {r['check']} fails ({r.get('note', '')})")
    return [] if accept_open else problems


def synthetic_jobs(refs: list[Reference], refs_path: Path) -> list[Job]:
    jobs = []
    for n, ref in enumerate(r for r in refs if r.kind == "synthetic"):
        wav = (Path(refs_path).parent / ref.audio).resolve()
        duration = read_wav(wav).duration
        call_id = f"syn-{n:04d}"
        turn = Turn(call_id, 0, "caller", SYNTHETIC_START, SYNTHETIC_START,
                    SYNTHETIC_START + duration, extra={"ref_id": ref.utterance_id})
        jobs.append(Job(call_id, wav, [turn]))
    return jobs


def run_stage(export_dir: Path, refs: list[Reference], meta: RefsMeta, refs_path: Path,
              adapters: list, out_dir: Path, *, roles: dict | None = None, speed: float = 1.0,
              concurrency: int = 4, vad: str = "oracle", keywords: list[str] | None = None,
              context: dict | None = None, progress=None, nohint_adapters: list | None = None,
              load_streams: int = 0) -> dict:
    turns = load_turns(export_dir)
    problems = check_refs(refs, meta, turns, {a.vendor for a in adapters})
    if problems:
        raise StageError("references unfit for this run: " + "; ".join(problems))
    jobs = export_jobs(export_dir, turns) + synthetic_jobs(refs, refs_path)
    if not jobs:
        raise StageError("no call has a separate caller channel; Stage 2 needs one")
    out_dir = Path(out_dir)
    (out_dir / "stt").mkdir(parents=True, exist_ok=True)

    async def go():
        return await asyncio.gather(*(run_vendor(a, jobs, concurrency=concurrency, speed=speed,
                                                 vad=vad, on_call=progress) for a in adapters))

    results = asyncio.run(go())
    nohint_results = []
    if nohint_adapters:
        async def go_nohints():
            return await asyncio.gather(*(run_vendor(a, jobs, concurrency=concurrency,
                                                     speed=speed, vad=vad)
                                          for a in nohint_adapters))
        nohint_results = asyncio.run(go_nohints())
    load = []
    if load_streams > 0:
        load = run_load(adapters, jobs, load_streams, speed, vad)
    for adapter, result in zip(adapters, results, strict=True):
        result["role"] = (roles or {}).get(adapter.label, "candidate")
        slug = "".join(c if c.isalnum() else "-" for c in adapter.label.lower()).strip("-")
        (out_dir / "stt" / f"{slug}.hyps.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=1))
    scored = score_all(results, refs, keywords or [])
    boosting = []
    if nohint_results:
        plain = score_all(nohint_results, refs, keywords or [])["vendors"]
        with_hints = {v["label"]: v for v in scored["vendors"]}
        for adapter, v in zip(nohint_adapters, plain, strict=True):
            w = with_hints[adapter.base_label]
            boosting.append({"label": adapter.base_label, "with": w["entities"],
                             "without": v["entities"], "entities_n": w["entities_n"],
                             "wer_with": w["wer"], "wer_without": v["wer"]})
    cut_clips(scored["largest_errors"], jobs, out_dir)
    summary = {
        "stage": "offline_stt",
        "context": context or {},
        "settings": {"speed": speed, "vad": vad, "concurrency": concurrency,
                     "replay": all(not getattr(a, "real_time", True) for a in adapters)},
        "export": {"calls": len({t.call_id for t in turns}),
                   "caller_utterances": sum(1 for t in turns if t.speaker == "caller"),
                   "stt_ready_calls": len(export_jobs(export_dir, turns))},
        "references": refs_summary(refs, meta),
        "keyword_boosting": boosting,
        "load": load,
        **scored,
    }
    (out_dir / "stt.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2))
    return summary


def refs_summary(refs: list[Reference], meta: RefsMeta) -> dict:
    recorded = [r for r in refs if r.kind == "recorded"]
    counts = {s: sum(1 for r in recorded if r.status == s)
              for s in ("kept", "fixed", "masked", "dropped")}
    return {"recorded": len(recorded), "synthetic": len(refs) - len(recorded), **counts,
            "teachers": meta.teachers, "judge": meta.judge, "excluded": meta.excluded,
            "judge_gold_agreement": meta.judge_gold_agreement, "reduced": meta.reduced}


def cut_clips(errors: list[dict], jobs: list[Job], out_dir: Path, pad_s: float = 0.3) -> None:
    """A short WAV per largest error, next to the report, so the Play button works offline."""
    clip_dir = Path(out_dir) / "stt" / "clips"
    by_ref = {}
    for job in jobs:
        for t in job.turns:
            by_ref[t.extra.get("ref_id", t.utterance_id)] = (job, t)
    for x in errors:
        hit = by_ref.get(x["utterance_id"])
        if hit is None:
            continue
        job, turn = hit
        audio = read_wav(job.wav)
        start = max(0.0, turn.offset - pad_s)
        end = min(audio.duration, turn.end - turn.call_started_at + pad_s)
        clip_dir.mkdir(parents=True, exist_ok=True)
        name = "".join(c if c.isalnum() else "_" for c in x["utterance_id"]) + ".wav"
        write_wav(clip_dir / name, audio.slice(start, end), audio.sample_rate)
        x["clip"] = f"stt/clips/{name}"


def run_load(adapters: list, jobs: list[Job], streams: int, speed: float, vad: str) -> list[dict]:
    """S8: the longest call streamed `streams` times at once to each vendor."""
    from .metrics import percentile

    job = max(jobs, key=lambda j: max(t.end for t in j.turns) - j.turns[0].call_started_at)
    out = []
    for adapter in adapters:
        res = asyncio.run(run_vendor(adapter, [job] * streams, concurrency=streams,
                                     speed=speed, vad=vad))
        lat = [u["latency_ms"] for u in res["utterances"] if u["latency_ms"] is not None]
        codes = sorted({c["close_code"] for c in res["calls"] if c["close_code"]})
        out.append({
            "label": adapter.label, "streams": streams,
            "vendor_errors": sum(1 for c in res["calls"] if c["error_kind"] == "vendor"),
            "client_hangups": sum(1 for c in res["calls"] if c["error_kind"] == "client_hangup"),
            "close_codes": codes,
            "p50": percentile(lat, 50) if res["latency_measured"] else None,
            "p90": percentile(lat, 90) if res["latency_measured"] else None,
        })
    return out
