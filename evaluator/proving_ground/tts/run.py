"""Stage 4 orchestration: render every item with every TTS arm, judge, time, count."""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path

from ..catalog import Catalog
from ..export.audio import write_wav
from ..export.schema import Turn
from ..keys import KeyStore
from ..stt.build import BuildError
from ..stt.metrics import percentile
from ..stt.run import Arm, StageError
from .judge import TYPE_LABELS, calibration_ok, judge_clip, vendor_of
from .render import render
from .terms import Item

LINE_DEFAULT = ("mulaw", 8000)
DEFAULT_PACE_S = 0.08  # seconds per word when the export has no token timings


def make_tts_adapter(arm: Arm, catalog: Catalog, store: KeyStore | None = None,
                     replay_script: Path | None = None):
    from ..stt.adapters.pipecat import build_kwargs, import_object
    from .adapters.pipecat import PipecatTTSAdapter
    from .adapters.replay import ReplayTTSAdapter

    if replay_script is not None:
        if not Path(replay_script).exists():
            raise BuildError(f"no replay script for {arm.label}: {replay_script}")
        return ReplayTTSAdapter(replay_script, arm.label, arm.vendor)
    binding = catalog.match(arm.service or "")
    if binding is None or binding.framework != "pipecat":
        raise BuildError(f"{arm.label}: only Pipecat services run offline so far "
                         f"({arm.service or 'no service named in the plan'})")
    if binding.transport != "websocket":
        raise BuildError(f"{arm.label}: {binding.key} is a {binding.transport} service; "
                         "candidates are tested over streaming endpoints only")
    key = (store or KeyStore()).resolve(arm.provider)
    if key is None:
        raise BuildError(f"{arm.label}: key missing. Run `pg keys add {arm.provider}`.")
    try:
        cls = import_object(arm.service)
        kwargs = build_kwargs(arm.args, binding.nested, cls)
    except (ImportError, AttributeError, ValueError, TypeError) as exc:
        raise BuildError(f"{arm.label}: cannot build {arm.service}: {exc}") from None
    return PipecatTTSAdapter(cls, kwargs, arm.label, arm.vendor, api_key=key)


def turn_tokens(turn: Turn) -> tuple[list[tuple[float, str]], bool]:
    """Tokens with offsets from the first one. True if the pace came from the export."""
    logged = turn.extra.get("llm_tokens")
    if logged:
        base = float(logged[0][0])
        return [(round(float(t) - base, 4), str(x)) for t, x in logged], True
    words = turn.text.split()
    return [(round(i * DEFAULT_PACE_S, 4), w + (" " if i < len(words) - 1 else ""))
            for i, w in enumerate(words)], False


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def run_stage4(items: list[Item], latency_turns: list[Turn], adapters: list, judge,
               out_dir: Path, *, roles: dict | None = None, line=LINE_DEFAULT,
               speed: float = 1.0, concurrency: int = 4, repeats: int = 3,
               interrupt_turns: int = 20, interrupt_after_s: float = 0.5,
               calibration: dict | None = None, load_streams: int = 0,
               context: dict | None = None) -> dict:
    tested = {a.vendor for a in adapters}
    if vendor_of(judge.model) in tested:
        raise StageError(f"the judge {judge.model} is from a vendor under test; pick a judge "
                         "outside the candidate set")
    encoding, rate = line
    out_dir = Path(out_dir)
    sem = asyncio.Semaphore(max(1, concurrency))

    async def one(adapter, tokens, **kw):
        async with sem:
            return await render(adapter, tokens, rate, speed=speed, **kw)

    async def render_all(adapter):
        clips = await asyncio.gather(*(one(adapter, [(0.0, i.text)]) for i in items))
        timed, paced = [], []
        for t in latency_turns:
            tokens, logged = turn_tokens(t)
            paced.append(logged)
            timed.append(one(adapter, tokens))
        lat = await asyncio.gather(*timed)
        stop = await asyncio.gather(*(one(adapter, turn_tokens(t)[0],
                                          interrupt_after_s=interrupt_after_s)
                                      for t in latency_turns[:interrupt_turns]))
        load = []
        if load_streams and latency_turns:
            longest = max(latency_turns, key=lambda t: len(t.text))
            load = await asyncio.gather(*(render(adapter, turn_tokens(longest)[0], rate,
                                                 speed=speed) for _ in range(load_streams)))
        return clips, lat, stop, load, all(paced) if paced else False

    ok, why = calibration_ok(calibration, judge.model)
    vendors = []
    errors_found = []
    for adapter in adapters:
        clips, lat, stop, load, paced = asyncio.run(render_all(adapter))
        slug = _slug(adapter.label)
        verdicts = []
        for item, clip in zip(items, clips, strict=True):
            row = {"id": item.id, "kind": item.kind, "category": item.category,
                   "term": item.term, "error": clip.error, "error_kind": clip.error_kind,
                   "close_code": clip.close_code}
            if clip.error or not clip.frames:
                row["verdict"] = None
                verdicts.append(row)
                continue
            path = out_dir / "tts" / "audio" / slug / f"{item.id}.wav"
            path.parent.mkdir(parents=True, exist_ok=True)
            write_wav(path, clip.pcm(rate), rate, encoding)
            v = judge_clip(judge, path, item.text, f"{adapter.vendor}|{item.id}",
                           repeats=repeats)
            row.update({"verdict": v.error, "type": v.type, "words": v.words, "note": v.note,
                        "agree": v.agree, "invalid": v.invalid,
                        "clip": str(path.relative_to(out_dir))})
            verdicts.append(row)
            if v.error:
                errors_found.append({"vendor": adapter.label, "text": item.term if item.kind
                                     != "turn" else item.text, "type": TYPE_LABELS.get(v.type,
                                                                                         v.type),
                                     "note": v.note, "clip": row["clip"], "kind": item.kind})
        judged = [r for r in verdicts if r["verdict"] is not None]
        terms = [r for r in judged if r["kind"] == "term"]
        fixed = [r for r in judged if r["kind"] == "fixed"]
        turns = [r for r in judged if r["kind"] == "turn"]
        first = [c.first_audio_ms for c in lat if c.first_audio_ms is not None and not c.error]
        stops = [c.stop_ms for c in stop if c.stop_ms is not None and not c.error]
        everything = clips + lat + stop
        load_first = [c.first_audio_ms for c in load if c.first_audio_ms is not None]
        vendors.append({
            "label": adapter.label, "vendor": adapter.vendor,
            "role": (roles or {}).get(adapter.label, "candidate"),
            "items": len(items), "judged": len(judged),
            "errors_per_100_terms": (100 * sum(r["verdict"] for r in terms) / len(terms)
                                     if terms and ok else None),
            "number_date_reading": (sum(not r["verdict"] for r in fixed) / len(fixed)
                                    if fixed and ok else None),
            "skipped_per_100_turns": (100 * sum(r["type"] == "skipped_or_added" for r in turns)
                                      / len(turns) if turns and ok else None),
            "errors_by_type": {t: sum(1 for r in judged if r.get("type") == t and r["verdict"])
                               for t in TYPE_LABELS},
            "first_audio_ms": {f"p{p}": percentile(first, p) if (speed == 1.0 or not
                                                                  adapter.real_time) else None
                               for p in (10, 50, 90, 99)},
            "token_pace": "logged" if paced else "estimated",
            "stop_after_interrupt_ms": percentile(stops, 50),
            "vendor_errors": sum(1 for c in everything if c.error_kind == "vendor"),
            "client_hangups": sum(1 for c in everything if c.error_kind == "client_hangup"),
            "close_codes": sorted({c.close_code for c in everything if c.close_code}),
            "judge_agreement": (sum(r["agree"] for r in judged) / len(judged)) if judged
            else None,
            "judge_invalid": sum(r.get("invalid", 0) for r in judged),
            "load": ({"streams": load_streams,
                      "vendor_errors": sum(1 for c in load if c.error_kind == "vendor"),
                      "close_codes": sorted({c.close_code for c in load if c.close_code}),
                      "p50": percentile(load_first, 50), "p90": percentile(load_first, 90)}
                     if load else None),
        })
        (out_dir / "tts").mkdir(parents=True, exist_ok=True)
        (out_dir / "tts" / f"{slug}.verdicts.json").write_text(
            json.dumps(verdicts, ensure_ascii=False, indent=1))
    agreement = [v["judge_agreement"] for v in vendors if v["judge_agreement"] is not None]
    summary = {
        "stage": "offline_tts", "context": context or {},
        "settings": {"line": f"{encoding}/{rate}", "speed": speed, "repeats": repeats,
                     "replay": all(not a.real_time for a in adapters),
                     "interrupt_after_s": interrupt_after_s},
        "items": {"terms": sum(i.kind == "term" for i in items),
                  "fixed": sum(i.kind == "fixed" for i in items),
                  "turns": sum(i.kind == "turn" for i in items),
                  "latency_turns": len(latency_turns)},
        "judge": {"model": judge.model, "calibration": calibration, "counts_shown": ok,
                  "withheld_because": why or None,
                  "agreement": min(agreement) if agreement else None},
        "vendors": vendors,
        "errors_found": errors_found if ok else [],
    }
    (out_dir / "tts.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2))
    return summary
