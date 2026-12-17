"""The ``pg`` command line.

Key values are read only from a hidden prompt (or stdin with ``--stdin``) and are
never printed. Every line this CLI prints passes through the scrubber.
"""

from __future__ import annotations

import getpass
import json
import logging
import sys
from pathlib import Path

import click

from . import __version__
from .catalog import load_catalog
from .keys import KeyStore, KeyStoreError, looks_like_key
from .keys.probe import scope_test
from .redact import Secret, install_log_filter, scrub

log = logging.getLogger("proving_ground")


def say(text: str = "", err: bool = False) -> None:
    click.echo(scrub(text), err=err)


def fail(text: str, code: int = 1) -> None:
    say(f"error: {text}", err=True)
    sys.exit(code)


@click.group()
@click.version_option(__version__, prog_name="pg")
def main() -> None:
    """Proving Ground: test, compare and safely switch STT and TTS vendors."""
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    install_log_filter()


# -- keys ----------------------------------------------------------------------


@main.group()
def keys() -> None:
    """Enter, check and remove provider keys. Values are never shown."""


@keys.command("add")
@click.argument("provider")
@click.argument("extra", nargs=-1, required=False)
@click.option("--ref", "ref", help="Secrets-manager reference instead of a value: "
              "aws-sm://, gcp-sm://, vault:// or op://")
@click.option("--stdin", "from_stdin", is_flag=True, help="Read the value from stdin (CI).")
def keys_add(provider: str, extra: tuple[str, ...], ref: str | None, from_stdin: bool) -> None:
    """Store a key for PROVIDER in the OS keychain, or register a reference."""
    store = KeyStore()
    if extra:
        flagged = any(looks_like_key(e) for e in extra)
        fail("keys are never passed as arguments"
             + (" — that argument looks like a key. It was not stored; rotate it with the "
                "vendor, because it is now in your shell history." if flagged else ".")
             + " Run `pg keys add <provider>` and paste at the hidden prompt.")
    try:
        if ref:
            where = store.add_reference(provider, ref)
        else:
            store.validate_provider(provider)
            if from_stdin:
                raw = sys.stdin.readline().rstrip("\r\n")
            else:
                if not sys.stdin.isatty():
                    fail("no terminal for a hidden prompt; use --stdin or --ref")
                raw = getpass.getpass("Paste key (hidden): ")
            if not raw.strip():
                fail("empty key; nothing stored")
            where = store.add_value(provider, Secret(raw.strip()))
            del raw
    except KeyStoreError as exc:
        fail(str(exc))
    say(f"✓ stored in {where}")


@keys.command("check")
@click.argument("providers", nargs=-1)
@click.option("--scope-test", "do_scope", is_flag=True,
              help="Make one cheap authenticated request per provider.")
@click.option("--json", "as_json", is_flag=True)
def keys_check(providers: tuple[str, ...], do_scope: bool, as_json: bool) -> None:
    """Show set / missing (and scope-test results) for each provider."""
    store = KeyStore()
    catalog = load_catalog()
    names = list(providers) or store.providers()
    rows = []
    for name in names:
        st = store.status(name)
        row = {"provider": name, "key": st.state, "stored_in": st.stored_in}
        if st.detail:
            row["detail"] = st.detail
        if do_scope and st.state == "set":
            spec = (catalog.provider(name) or {}).get("scope_test")
            res = scope_test(name, spec, store.resolve(name))
            row["scope_test"] = res.state
            if res.detail:
                row["scope_detail"] = res.detail
        rows.append(row)
    if as_json:
        say(json.dumps(rows, indent=2))
        return
    if not rows:
        say("no keys registered; run `pg keys add <provider>`")
        return
    for row in rows:
        state = "ok" if row["key"] == "set" else row["key"]
        extra = ""
        if "scope_test" in row:
            extra = " · scope test " + row["scope_test"]
            if row.get("scope_detail"):
                extra += f" ({row['scope_detail']})"
        if row.get("detail"):
            extra += f" ({row['detail']})"
        where = f" · {row['stored_in']}" if row.get("stored_in") else ""
        say(f"{row['provider']} {state}{where}{extra}")
    if any(r["key"] != "set" for r in rows):
        sys.exit(2)


@keys.command("remove")
@click.argument("provider")
def keys_remove(provider: str) -> None:
    """Delete PROVIDER's key from the keychain, or forget its reference."""
    try:
        removed = KeyStore().remove(provider)
    except KeyStoreError as exc:
        fail(str(exc))
    say(f"✓ removed {provider}" if removed else f"{provider} was not registered")


# -- setup ---------------------------------------------------------------------


@main.group()
def setup() -> None:
    """Stage 0 inspection and Stage 1 setup checks."""


def _run(path, branch, plan, baseline, scope_tests, with_keys):
    from .setup.run import run_setup  # noqa: PLC0415

    base = None
    if baseline:
        base = json.loads(Path(baseline).read_text())["results"]
    return run_setup(
        Path(path), branch=branch, plan_path=Path(plan) if plan else None,
        store=KeyStore() if with_keys else None, run_scope_tests=scope_tests, baseline=base,
    )


@setup.command("inspect")
@click.argument("path", default=".", type=click.Path(exists=True, file_okay=False))
@click.option("--branch", help="The branch that is deployed.")
@click.option("--json", "as_json", is_flag=True)
def setup_inspect(path, branch, as_json):
    """Stage 0: read-only stack map and audit findings."""
    result = _run(path, branch, None, None, False, False)
    if as_json:
        say(json.dumps({k: result[k] for k in ("git", "entry_points", "profile", "services",
                                               "findings")}, indent=2, default=str))
        return
    from .report.text import stack_map  # noqa: PLC0415

    say(stack_map(result))


@setup.command("check")
@click.argument("path", default=".", type=click.Path(exists=True, file_okay=False))
@click.option("--branch", help="The branch that is deployed.")
@click.option("--plan", type=click.Path(exists=True, dir_okay=False),
              help="proving-ground.toml (default: <path>/proving-ground.toml)")
@click.option("--baseline", type=click.Path(exists=True, dir_okay=False),
              help="A previous setup.json; checks that failed there and pass now show as Fixed.")
@click.option("--scope-test", "scope_tests", is_flag=True, help="Run key scope tests too.")
@click.option("--no-keys", is_flag=True, help="Skip the key status table.")
@click.option("--out", type=click.Path(file_okay=False), default="pg-out",
              help="Folder for setup.json and SetupCheck.html")
@click.option("--json", "as_json", is_flag=True, help="Print the JSON result.")
def setup_check(path, branch, plan, baseline, scope_tests, no_keys, out, as_json):
    """Stage 1: run every setup check on every incumbent and candidate."""
    from .report.setup import render_setup  # noqa: PLC0415
    from .report.text import summary  # noqa: PLC0415

    result = _run(path, branch, plan, baseline, scope_tests, not no_keys)
    out_dir = Path(out)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "setup.json").write_text(json.dumps(result, indent=2, default=str))
    (out_dir / "SetupCheck.html").write_text(render_setup(result))
    if as_json:
        say(json.dumps(result, indent=2, default=str))
    else:
        say(summary(result))
        say(f"\nreport: {out_dir / 'SetupCheck.html'}")
    failing = [r for r in result["results"] if r["status"] == "fail"]
    sys.exit(1 if failing else 0)



# ---------------------------------------------------------------- export (PR 1 output)


@main.group()
def export() -> None:
    """The call export the timing pull request writes."""


@export.command("validate")
@click.argument("export_dir", type=click.Path(exists=True, file_okay=False))
@click.option("--no-audio", is_flag=True, help="Skip reading the WAV files.")
@click.option("--json", "as_json", is_flag=True)
def export_validate(export_dir, no_audio, as_json):
    """Check turns.jsonl and the per-side WAVs before any test reads them."""
    from .export import validate_export  # noqa: PLC0415

    summary = validate_export(Path(export_dir), check_audio=not no_audio)
    if as_json:
        say(json.dumps(summary.to_dict(), indent=2))
    else:
        say(f"calls {summary.calls} · caller turns {summary.caller_turns} · agent turns "
            f"{summary.agent_turns} · calls ready for STT {summary.stt_ready_calls}")
        if summary.sample_rates:
            rates = ", ".join(f"{r} Hz × {n}" for r, n in sorted(summary.sample_rates.items()))
            encs = ", ".join(f"{k} × {n}" for k, n in sorted(summary.encodings.items()))
            say(f"caller audio: {rates}; {encs}")
        for issue in summary.issues:
            say(f"  {issue.severity:5}  {issue.where}: {issue.message}")
        say("ok" if summary.ok else "export has errors")
    sys.exit(0 if summary.ok else 1)


# ---------------------------------------------------------------- references


def _plan(path, plan):
    from .setup.plan import load_plan  # noqa: PLC0415

    return load_plan(Path(path), Path(plan) if plan else None)


def _tested_vendors(plan) -> set[str]:
    return {c.get("vendor") for c in plan.candidates if c.get("arm") == "stt"}


@main.group()
def refs() -> None:
    """Machine-built reference transcripts. Claude never transcribes audio."""


@refs.command("build")
@click.argument("export_dir", type=click.Path(exists=True, file_okay=False))
@click.option("--out", "out", default="refs/refs.jsonl", type=click.Path(dir_okay=False))
@click.option("--path", "repo", default=".", type=click.Path(exists=True, file_okay=False),
              help="The agent repo holding proving-ground.toml.")
@click.option("--plan", type=click.Path(exists=True, dir_okay=False))
@click.option("--teacher", "teachers", multiple=True,
              help="vendor:model; repeat. Default: [agent] reference_teachers in the plan.")
@click.option("--judge", help="vendor:model of the audio judge.")
@click.option("--cmd", "cmd", help="The internal pipeline command (default $PG_REFS_CMD).")
def refs_build(export_dir, out, repo, plan, teachers, judge, cmd):
    """Run the reference pipeline, leaving out every vendor tested in this run."""
    from .export import load_turns  # noqa: PLC0415
    from .refs.model import RefsError  # noqa: PLC0415
    from .refs.pipeline import build_job, plan_teachers, run_pipeline  # noqa: PLC0415

    p = _plan(repo, plan)
    teachers = list(teachers) or list(p.agent.get("reference_teachers", []))
    judge = judge or p.agent.get("reference_judge")
    fallbacks = list(p.agent.get("reference_judge_fallbacks", []))
    tp = plan_teachers(teachers, judge, _tested_vendors(p), fallbacks)
    for line in tp.excluded:
        say(f"excluded: {line}")
    out_path = Path(out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    job = build_job(load_turns(Path(export_dir)), Path(export_dir), tp, out_path)
    try:
        refs_, meta = run_pipeline(job, tp, cmd)
    except RefsError as exc:
        fail(str(exc))
    say(f"{len(refs_)} references from {', '.join(meta.teachers)}; judge {meta.judge}"
        + (" (reduced teacher set)" if meta.reduced else ""))


@refs.command("check")
@click.argument("export_dir", type=click.Path(exists=True, file_okay=False))
@click.option("--refs", "refs_path", required=True, type=click.Path(exists=True, dir_okay=False))
@click.option("--path", "repo", default=".", type=click.Path(exists=True, file_okay=False))
@click.option("--plan", type=click.Path(exists=True, dir_okay=False))
def refs_check(export_dir, refs_path, repo, plan):
    """Check a reference set is fit for this run (teachers, coverage, statuses)."""
    from .export import load_turns  # noqa: PLC0415
    from .refs.model import RefsError, load_refs  # noqa: PLC0415
    from .refs.pipeline import check_refs  # noqa: PLC0415

    try:
        refs_, meta = load_refs(Path(refs_path))
    except RefsError as exc:
        fail(str(exc))
    problems = check_refs(refs_, meta, load_turns(Path(export_dir)),
                          _tested_vendors(_plan(repo, plan)))
    counts = {}
    for r in refs_:
        counts[r.status if r.kind == "recorded" else "synthetic"] = counts.get(
            r.status if r.kind == "recorded" else "synthetic", 0) + 1
    say(" · ".join(f"{k} {v}" for k, v in sorted(counts.items())))
    for line in problems:
        say(f"  error  {line}")
    sys.exit(1 if problems else 0)


# ---------------------------------------------------------------- stage 2


@main.group()
def stt() -> None:
    """Stage 2: offline STT on the customer's own caller audio."""


def _adapters(arms, replay_dir, catalog):
    from .stt.build import BuildError, make_adapter  # noqa: PLC0415

    store = None if replay_dir else KeyStore()
    out = []
    for arm in arms:
        script = Path(replay_dir) / f"{arm.vendor}.jsonl" if replay_dir else None
        try:
            out.append(make_adapter(arm, catalog, store, script))
        except BuildError as exc:
            fail(str(exc))
    return out


def _nohint_adapters(arms, replay_dir, catalog):
    """S7: the same arms with every keyword-hint argument removed."""
    from dataclasses import replace  # noqa: PLC0415

    from .stt.build import BuildError, make_adapter  # noqa: PLC0415

    store = None if replay_dir else KeyStore()
    out = []
    for arm in arms:
        binding = catalog.match(arm.service or "")
        paths = set(binding.fields.get("keywords", [])) if binding else set()
        hinted = {k for k in arm.args if k in paths}
        if not hinted:
            continue
        bare = replace(arm, args={k: v for k, v in arm.args.items() if k not in hinted})
        script = Path(replay_dir) / f"{arm.vendor}.nohints.jsonl" if replay_dir else None
        try:
            adapter = make_adapter(bare, catalog, store, script, label=f"{arm.label} · no hints")
        except BuildError as exc:
            fail(str(exc))
        adapter.base_label = arm.label
        out.append(adapter)
    return out


@stt.command("run")
@click.argument("export_dir", type=click.Path(exists=True, file_okay=False))
@click.option("--refs", "refs_path", required=True, type=click.Path(exists=True, dir_okay=False))
@click.option("--path", "repo", default=".", type=click.Path(exists=True, file_okay=False),
              help="The agent repo holding proving-ground.toml.")
@click.option("--plan", type=click.Path(exists=True, dir_okay=False))
@click.option("--only", multiple=True, help="Run only these vendors (repeat).")
@click.option("--setup", "setup_json", type=click.Path(dir_okay=False),
              help="setup.json from Stage 1 (default <out>/setup.json).")
@click.option("--accept-open-setup", is_flag=True,
              help="Run even though Stage 1 still fails for an STT arm.")
@click.option("--speed", default=1.0, show_default=True,
              help="1 is recorded speed. Time to final is measured only at 1.")
@click.option("--concurrency", default=4, show_default=True, help="Calls at once per vendor.")
@click.option("--vad", type=click.Choice(["oracle", "none"]), default="oracle", show_default=True)
@click.option("--hints-ab", is_flag=True,
              help="S7: also run each arm without its keyword hints and compare entities.")
@click.option("--load-streams", default=0, show_default=True,
              help="S8: parallel streams per vendor (use the plan's peak with --load-peak).")
@click.option("--load-peak", is_flag=True, help="S8 at [agent] peak_concurrent_calls.")
@click.option("--replay", "replay_dir", type=click.Path(exists=True, file_okay=False),
              help="Deterministic replay scripts instead of live services (tests and demos).")
@click.option("--out", default="pg-out", type=click.Path(file_okay=False), show_default=True)
def stt_run(export_dir, refs_path, repo, plan, only, setup_json, accept_open_setup, speed,
            concurrency, vad, hints_ab, load_streams, load_peak, replay_dir, out):
    """Stream every caller channel to every STT arm in the plan, score, and report."""
    from .refs.model import RefsError, load_refs  # noqa: PLC0415
    from .report.stt import render_stt  # noqa: PLC0415
    from .stt.run import StageError, plan_arms, run_stage, setup_gate  # noqa: PLC0415

    p = _plan(repo, plan)
    catalog = load_catalog()
    try:
        arms = plan_arms(p, catalog)
    except StageError as exc:
        fail(str(exc))
    if only:
        unknown = set(only) - {a.vendor for a in arms}
        if unknown:
            fail(f"not an STT arm in the plan: {', '.join(sorted(unknown))}. Add it to "
                 "proving-ground.toml first; only planned vendors are tested.")
        arms = [a for a in arms if a.vendor in only]
    if not arms:
        fail("the plan has no STT arms. Add [[candidates]] with arm = \"stt\".")
    out_dir = Path(out)
    gate = setup_gate(arms, Path(setup_json) if setup_json else out_dir / "setup.json",
                      accept_open_setup)
    if gate:
        fail("Stage 1 is not clean for these STT arms:\n  " + "\n  ".join(gate)
             + "\nFix them, or pass --accept-open-setup to run anyway.")
    try:
        refs_, meta = load_refs(Path(refs_path))
    except RefsError as exc:
        fail(str(exc))
    adapters = _adapters(arms, replay_dir, catalog)
    nohint = _nohint_adapters(arms, replay_dir, catalog) if hints_ab else []
    if load_peak:
        load_streams = int(p.agent.get("peak_concurrent_calls") or 0)
        if not load_streams:
            fail("--load-peak needs [agent] peak_concurrent_calls in the plan")
    keywords = list(p.agent.get("entities", []))
    for arm in arms:
        for k, v in arm.args.items():
            if k.split(".")[-1] in ("keywords", "keyterm", "keyterms") and isinstance(v, list):
                keywords += [x for x in v if x not in keywords]
    context = {"customer": p.agent.get("customer"), "agent": p.agent.get("name")}
    done = [0]

    def progress(run):
        done[0] += 1
        if run.error:
            say(f"  {run.call_id}: {run.error_kind} {run.error}", err=True)

    try:
        summary = run_stage(Path(export_dir), refs_, meta, Path(refs_path), adapters, out_dir,
                            roles={a.label: a.role for a in arms}, speed=speed,
                            concurrency=concurrency, vad=vad, keywords=keywords,
                            context=context, progress=progress, nohint_adapters=nohint,
                            load_streams=load_streams)
    except StageError as exc:
        fail(str(exc))
    (out_dir / "OfflineSTT.html").write_text(render_stt(summary, _available(out_dir)))
    for v in summary["vendors"]:
        t = v["time_to_final_ms"]
        p50 = "—" if t["p50"] is None else f"{t['p50']:.0f} ms"
        wer = "—" if v["wer"] is None else f"{v['wer'] * 100:.1f}%"
        say(f"{v['label']}: WER {wer} · time to final P50 {p50} · vendor errors "
            f"{v['vendor_errors']} · client hang-ups {v['client_hangups']}")
    say(f"\nreport: {out_dir / 'OfflineSTT.html'}")


def _available(out_dir: Path) -> set[str]:
    return {p.name for p in Path(out_dir).glob("*.html")}


@main.group()
def bvc() -> None:
    """Stage 3: noise and background voice cancellation."""


@bvc.command("run")
@click.argument("export_dir", type=click.Path(exists=True, file_okay=False))
@click.option("--refs", "refs_path", required=True, type=click.Path(exists=True, dir_okay=False))
@click.option("--path", "repo", default=".", type=click.Path(exists=True, file_okay=False))
@click.option("--plan", type=click.Path(exists=True, dir_okay=False))
@click.option("--share", default=0.2, show_default=True, help="Share of calls taken as noisy.")
@click.option("--compare-stt", help="STT vendor for the filter comparison table.")
@click.option("--setup", "setup_json", type=click.Path(dir_okay=False))
@click.option("--accept-open-setup", is_flag=True)
@click.option("--speed", default=1.0, show_default=True)
@click.option("--concurrency", default=4, show_default=True)
@click.option("--vad", type=click.Choice(["oracle", "none"]), default="oracle", show_default=True)
@click.option("--replay", "replay_dir", type=click.Path(exists=True, file_okay=False),
              help="Replay scripts <stt vendor>.<filter>.jsonl; filters become a noise gate.")
@click.option("--out", default="pg-out", type=click.Path(file_okay=False), show_default=True)
def bvc_run(export_dir, refs_path, repo, plan, share, compare_stt, setup_json,
            accept_open_setup, speed, concurrency, vad, replay_dir, out):
    """Noisiest calls through each filter, then each STT arm; writes BVC.html."""
    from .bvc.run import plan_filters, run_stage3  # noqa: PLC0415
    from .refs.model import RefsError, load_refs  # noqa: PLC0415
    from .report.bvc import render_bvc  # noqa: PLC0415
    from .stt.build import BuildError, make_adapter  # noqa: PLC0415
    from .stt.run import StageError, plan_arms, setup_gate  # noqa: PLC0415

    p = _plan(repo, plan)
    catalog = load_catalog()
    out_dir = Path(out)
    try:
        arms = plan_arms(p, catalog)
        filters, notes = plan_filters(p, catalog, arms)
    except StageError as exc:
        fail(str(exc))
    if not arms:
        fail("the plan has no STT arms; Stage 3 runs filters through them")
    gate = setup_gate(arms, Path(setup_json) if setup_json else out_dir / "setup.json",
                      accept_open_setup)
    if gate:
        fail("Stage 1 is not clean for these STT arms:\n  " + "\n  ".join(gate))
    try:
        refs_, meta = load_refs(Path(refs_path))
    except RefsError as exc:
        fail(str(exc))
    store = None if replay_dir else KeyStore()

    def make_stt(arm, filter_key):
        script = Path(replay_dir) / f"{arm.vendor}.{filter_key}.jsonl" if replay_dir else None
        label = f"{arm.label} · {filter_key}"
        try:
            return make_adapter(arm, catalog, store, script, label=label)
        except BuildError as exc:
            fail(str(exc))

    try:
        summary = run_stage3(Path(export_dir), refs_, meta, arms, filters, make_stt, out_dir,
                             share=share, speed=speed, concurrency=concurrency, vad=vad,
                             replay=bool(replay_dir), compare_stt=compare_stt, notes=notes,
                             context={"customer": p.agent.get("customer"),
                                      "agent": p.agent.get("name")})
    except StageError as exc:
        fail(str(exc))
    (out_dir / "BVC.html").write_text(render_bvc(summary, _available(out_dir)))
    for c in summary["compared"]:
        wer = "—" if c["wer"] is None else f"{c['wer'] * 100:.1f}%"
        say(f"{c['label']}: WER on noisy calls {wer}")
    say(f"\nreport: {out_dir / 'BVC.html'}")


@main.group()
def tts() -> None:
    """Stage 4: offline TTS."""


@tts.command("mine")
@click.argument("export_dir", type=click.Path(exists=True, file_okay=False))
@click.option("--scripts", default="devanagari,latin", show_default=True,
              help="Fixed number and date sets to add (devanagari, latin).")
@click.option("--terms", "limit", default=500, show_default=True)
@click.option("--turn-calls", default=100, show_default=True)
@click.option("--out", "out_path", default="pg-out/tts/items.jsonl", show_default=True,
              type=click.Path(dir_okay=False))
def tts_mine(export_dir, scripts, limit, turn_calls, out_path):
    """Mine terms and agent turns from an export into items.jsonl."""
    from .export.schema import load_turns  # noqa: PLC0415
    from .tts.terms import fixed_items, mine_terms, turn_items, write_items  # noqa: PLC0415

    turns = load_turns(Path(export_dir))
    texts = [t.text for t in turns if t.speaker == "agent" and t.text.strip()]
    items = (mine_terms(texts, limit) + fixed_items([s for s in scripts.split(",") if s])
             + turn_items(turns, calls=turn_calls))
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    write_items(Path(out_path), items)
    kinds = {k: sum(i.kind == k for i in items) for k in ("term", "fixed", "turn")}
    say(f"{kinds['term']} terms, {kinds['fixed']} fixed sentences, {kinds['turn']} turns "
        f"-> {out_path}")


def _judge(model, judge_cmd, judge_replay):
    from .tts.judge import CommandJudge, JudgeError, ReplayJudge  # noqa: PLC0415

    if judge_replay:
        return ReplayJudge(Path(judge_replay), model or "replay:judge")
    if not model:
        fail("--judge is required: an audio model from a vendor not under test, "
             "for example google:gemini-2.5-pro")
    try:
        return CommandJudge(model, judge_cmd)
    except JudgeError as exc:
        fail(str(exc))


@tts.command("calibrate")
@click.option("--gold", required=True, type=click.Path(exists=True, dir_okay=False),
              help="gold.jsonl: {clip, text, error} rows, clips relative to the file.")
@click.option("--judge", "model")
@click.option("--judge-cmd")
@click.option("--judge-replay", type=click.Path(exists=True, dir_okay=False))
@click.option("--out", "out_path", default="pg-out/tts/calibration.json", show_default=True,
              type=click.Path(dir_okay=False))
def tts_calibrate(gold, model, judge_cmd, judge_replay, out_path):
    """Measure the judge's precision and recall on the gold set."""
    from .tts.judge import GATE, calibrate  # noqa: PLC0415

    judge = _judge(model, judge_cmd, judge_replay)
    rows = [json.loads(x) for x in Path(gold).read_text(encoding="utf-8").splitlines()
            if x.strip()]
    cal = calibrate(judge, rows, Path(gold).parent)
    meta = Path(gold).with_name("gold.meta.json")  # {"name": ..., "maintainer": ...}
    if meta.exists():
        m = json.loads(meta.read_text(encoding="utf-8"))
        cal.update({"gold_name": m.get("name"), "gold_maintainer": m.get("maintainer")})
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    Path(out_path).write_text(json.dumps(cal, indent=2))
    f = lambda v: "—" if v is None else f"{v:.0%}"  # noqa: E731
    ok = (cal["precision"] or 0) >= GATE["precision"] and (cal["recall"] or 0) >= GATE["recall"]
    say(f"{judge.model}: precision {f(cal['precision'])}, recall {f(cal['recall'])} on "
        f"{cal['clips']} clips ({'passes' if ok else 'below'} the gate) -> {out_path}")


@tts.command("run")
@click.argument("export_dir", type=click.Path(exists=True, file_okay=False))
@click.option("--items", "items_path", type=click.Path(exists=True, dir_okay=False),
              help="items.jsonl from `pg tts mine` (default: mine now).")
@click.option("--path", "repo", default=".", type=click.Path(exists=True, file_okay=False))
@click.option("--plan", type=click.Path(exists=True, dir_okay=False))
@click.option("--only", multiple=True)
@click.option("--setup", "setup_json", type=click.Path(dir_okay=False))
@click.option("--accept-open-setup", is_flag=True)
@click.option("--judge", "model")
@click.option("--judge-cmd")
@click.option("--judge-replay", type=click.Path(exists=True, dir_okay=False))
@click.option("--calibration", type=click.Path(dir_okay=False),
              help="calibration.json from `pg tts calibrate` (default <out>/tts/).")
@click.option("--repeats", default=3, show_default=True, help="Judge passes per clip.")
@click.option("--line", default=None, help="Phone line as encoding/rate, e.g. mulaw/8000 "
              "(default: [agent] line in the plan, else mulaw/8000).")
@click.option("--latency-turns", default=100, show_default=True)
@click.option("--load-streams", default=0, show_default=True)
@click.option("--load-peak", is_flag=True)
@click.option("--speed", default=1.0, show_default=True)
@click.option("--concurrency", default=4, show_default=True)
@click.option("--replay", "replay_dir", type=click.Path(exists=True, file_okay=False),
              help="Replay scripts <vendor>.json instead of live services.")
@click.option("--out", default="pg-out", type=click.Path(file_okay=False), show_default=True)
def tts_run(export_dir, items_path, repo, plan, only, setup_json, accept_open_setup, model,
            judge_cmd, judge_replay, calibration, repeats, line, latency_turns, load_streams,
            load_peak, speed, concurrency, replay_dir, out):
    """Render every item with every TTS arm, judge each clip, time each turn; OfflineTTS.html."""
    from .export.schema import load_turns  # noqa: PLC0415
    from .report.tts import render_tts  # noqa: PLC0415
    from .stt.build import BuildError  # noqa: PLC0415
    from .stt.run import StageError, plan_arms, setup_gate  # noqa: PLC0415
    from .tts.run import make_tts_adapter, run_stage4  # noqa: PLC0415
    from .tts.terms import fixed_items, load_items, mine_terms, turn_items  # noqa: PLC0415

    p = _plan(repo, plan)
    catalog = load_catalog()
    try:
        arms = plan_arms(p, catalog, kind="tts")
    except StageError as exc:
        fail(str(exc))
    if only:
        arms = [a for a in arms if a.vendor in only]
    if not arms:
        fail("the plan has no TTS arms. Add [[candidates]] with arm = \"tts\".")
    out_dir = Path(out)
    gate = setup_gate(arms, Path(setup_json) if setup_json else out_dir / "setup.json",
                      accept_open_setup, kind="tts")
    if gate:
        fail("Stage 1 is not clean for these TTS arms:\n  " + "\n  ".join(gate)
             + "\nFix them, or pass --accept-open-setup to run anyway.")
    turns = load_turns(Path(export_dir))
    if items_path:
        items = load_items(Path(items_path))
    else:
        texts = [t.text for t in turns if t.speaker == "agent" and t.text.strip()]
        items = mine_terms(texts) + fixed_items(["devanagari", "latin"]) + turn_items(turns)
    agent_turns = sorted((t for t in turns if t.speaker == "agent" and t.text.strip()),
                         key=lambda t: (t.call_id, t.turn_index))[:latency_turns]
    line = line or p.agent.get("line") or "mulaw/8000"
    try:
        enc, rate = line.split("/")
        line_t = (enc, int(rate))
    except ValueError:
        fail(f"--line must look like mulaw/8000, not {line}")
    judge = _judge(model, judge_cmd, judge_replay)
    cal_path = Path(calibration) if calibration else out_dir / "tts" / "calibration.json"
    cal = json.loads(cal_path.read_text()) if cal_path.exists() else None
    store = None if replay_dir else KeyStore()
    adapters = []
    for arm in arms:
        script = Path(replay_dir) / f"{arm.vendor}.json" if replay_dir else None
        try:
            adapters.append(make_tts_adapter(arm, catalog, store, script))
        except BuildError as exc:
            fail(str(exc))
    if load_peak:
        load_streams = int(p.agent.get("peak_concurrent_calls") or 0)
        if not load_streams:
            fail("--load-peak needs [agent] peak_concurrent_calls in the plan")
    try:
        summary = run_stage4(items, agent_turns, adapters, judge, out_dir,
                             roles={a.label: a.role for a in arms}, line=line_t, speed=speed,
                             concurrency=concurrency, repeats=repeats, calibration=cal,
                             load_streams=load_streams,
                             context={"customer": p.agent.get("customer"),
                                      "agent": p.agent.get("name")})
    except StageError as exc:
        fail(str(exc))
    (out_dir / "OfflineTTS.html").write_text(render_tts(summary, _available(out_dir)))
    if not summary["judge"]["counts_shown"]:
        say(f"error counts withheld: {summary['judge']['withheld_because']}", err=True)
    for v in summary["vendors"]:
        e100 = v["errors_per_100_terms"]
        t = v["first_audio_ms"]["p50"]
        say(f"{v['label']}: errors per 100 terms {'—' if e100 is None else f'{e100:.1f}'} · "
            f"first audio P50 {'—' if t is None else f'{t:.0f} ms'} · vendor errors "
            f"{v['vendor_errors']} · client hang-ups {v['client_hangups']}")
    say(f"\nreport: {out_dir / 'OfflineTTS.html'}")


@main.group()
def sim() -> None:
    """Stage 5: simulation of the whole agent on each stack."""


@sim.command("power")
@click.option("--calls", "calls", multiple=True, type=int, help="Calls per copy (repeat).")
@click.option("--p", "p", default=0.9, show_default=True, help="Expected task completion.")
@click.option("--gap", type=float, help="Also print the calls needed for this gap (points).")
def sim_power(calls, p, gap):
    """Smallest task-completion gap a run can detect (one-sided, 95%, 80% power)."""
    from .sim.power import SIZES, calls_needed, detectable_gap  # noqa: PLC0415

    for n in calls or [s for s, _ in SIZES]:
        say(f"{n:>6,} calls per copy: about {detectable_gap(n, p) * 100:.1f} points")
    if gap:
        say(f"a {gap:g}-point gap needs {calls_needed(gap / 100, p):,} calls per copy")


@sim.command("mocks")
@click.argument("path", default=".", type=click.Path(exists=True, file_okay=False))
@click.option("--plan", type=click.Path(exists=True, dir_okay=False))
@click.option("--out", "out_path", default="pg-out/sim/mocks.json", show_default=True,
              type=click.Path(dir_okay=False))
def sim_mocks(path, plan, out_path):
    """Mock coverage: every tool behind the PG_MOCK_TOOLS flag. Exits 1 if one is not."""
    from .sim.mocks import scan  # noqa: PLC0415

    p = _plan(path, plan)
    tools = scan(Path(path), set(p.sim.get("pure_tools", [])))
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    Path(out_path).write_text(json.dumps([t.to_json() for t in tools], indent=1))
    for t in tools:
        say(f"{'mocked  ' if t.mocked else 'LIVE    '} {t.name:<24} {t.file}:{t.line}  {t.how}")
    live = [t for t in tools if not t.mocked]
    if not tools:
        say("no tools found (register_function or @function_tool)")
    if live:
        fail(f"{len(live)} tool(s) would reach a live system in simulation. Put each behind "
             "the PG_MOCK_TOOLS flag (its own pull request), or list a tool with no side "
             "effects under [sim] pure_tools for the team to approve.")


@sim.command("allow-hosts")
@click.option("--path", "repo", default=".", type=click.Path(exists=True, file_okay=False))
@click.option("--plan", type=click.Path(exists=True, dir_okay=False))
def sim_allow_hosts(repo, plan):
    """PG_SIM_ALLOW for the network guard: streaming endpoints of every planned vendor,
    plus [sim] allow_hosts (the LLM and anything else the team approves)."""
    from urllib.parse import urlparse  # noqa: PLC0415

    p = _plan(repo, plan)
    catalog = load_catalog()
    hosts: list[str] = []
    for c in p.candidates:
        spec = catalog.spec(c.get("arm"), c.get("vendor"))
        for url in ((spec.raw.get("endpoints") or {}).get("websocket", []) if spec else []):
            h = urlparse(url).hostname
            if h and h not in hosts:
                hosts.append(h)
    hosts += [h for h in p.sim.get("allow_hosts", []) if h not in hosts]
    say(",".join(hosts))


@sim.command("scenarios")
@click.argument("export_dir", type=click.Path(exists=True, file_okay=False))
@click.option("--n", "n", default=60, show_default=True)
@click.option("--seed", default=7, show_default=True)
@click.option("--recorded", default=0.3, show_default=True,
              help="Share of scenarios that play recorded caller turns.")
@click.option("--refs", "refs_path", type=click.Path(exists=True, dir_okay=False),
              help="refs.jsonl: recorded turns carry reference text instead of the "
                   "production STT text.")
@click.option("--out", default="pg-out/sim", show_default=True, type=click.Path(file_okay=False))
def sim_scenarios(export_dir, n, seed, recorded, refs_path, out):
    """Draft seeded scenarios that match the call mix; write scenarios.yaml and clips."""
    from collections import Counter  # noqa: PLC0415

    from .sim import scenarios as sc  # noqa: PLC0415

    refs_map = None
    if refs_path:
        from .refs.model import load_refs  # noqa: PLC0415

        rows, _ = load_refs(Path(refs_path))
        refs_map = {r.utterance_id: r.text for r in rows if r.status != "dropped"}
    drafts = sc.draft(Path(export_dir), n=n, seed=seed, recorded_share=recorded, refs=refs_map)
    if not drafts:
        fail("the export has no calls with caller turns")
    out_dir = Path(out)
    clips = sc.cut_audio(Path(export_dir), drafts, out_dir)
    sc.write(out_dir / "scenarios.yaml", drafts, seed, str(export_dir))
    kinds = ", ".join(f"{k} {v}" for k, v in sorted(
        Counter(s.persona_kind for s in drafts).items()))
    say(f"{len(drafts)} scenarios ({kinds}); {clips} recorded caller clips -> "
        f"{out_dir / 'scenarios.yaml'}")
    say("Write goal, success and expected_outcome for each from its hints, then have the "
        "team set approved: true. `pg sim check` must pass before a run.")


@sim.command("check")
@click.argument("scenarios_path", type=click.Path(exists=True, dir_okay=False))
def sim_check(scenarios_path):
    """Every scenario written, approved and with its clips. Exits 1 otherwise."""
    from .sim import scenarios as sc  # noqa: PLC0415

    problems = sc.check(sc.load(Path(scenarios_path)), Path(scenarios_path).parent)
    for x in problems:
        say(f"  {x}")
    if problems:
        fail(f"{len(problems)} problem(s) in {scenarios_path}")
    say("scenarios ready")


def _pairs(values, what):
    out = {}
    for v in values:
        name, sep, rest = v.partition("=")
        if not sep or not name or not rest:
            fail(f"{what} must look like NAME=VALUE, not {v}")
        out[name] = rest
    return out


def _svc(spec: str) -> dict:
    service, _, rest = spec.partition(":")
    out = {"service": service}
    if rest:
        out["voice" if service != "ollama" else "model"] = rest
    return out


@sim.command("suite")
@click.argument("scenarios_path", type=click.Path(exists=True, dir_okay=False))
@click.option("--copy", "copies", multiple=True, required=True,
              help="NAME=path/to/bot.py for each copy, incumbents first.")
@click.option("--path", "repo", default=".", type=click.Path(exists=True, file_okay=False))
@click.option("--plan", type=click.Path(exists=True, dir_okay=False))
@click.option("--voice", default="kokoro:af_heart", show_default=True,
              help="Simulator voice as service:voice; never a vendor under test.")
@click.option("--judge", "judge_spec", default="ollama:gemma4:12b", show_default=True,
              help="Judge LLM as service:model; never a vendor under test.")
@click.option("--transcriber", default="moonshine", show_default=True)
@click.option("--runs", default=3, show_default=True)
@click.option("--no-line-filter", is_flag=True)
@click.option("--out", default="pg-out/sim/pipecat", show_default=True,
              type=click.Path(file_okay=False))
def sim_suite(scenarios_path, copies, repo, plan, voice, judge_spec, transcriber, runs,
              no_line_filter, out):
    """Write a Pipecat Evals manifest and scenario files for the copies."""
    from .sim import scenarios as sc  # noqa: PLC0415
    from .sim.pipecat_evals import SuiteError, write_suite  # noqa: PLC0415

    found = sc.load(Path(scenarios_path))
    problems = sc.check(found, Path(scenarios_path).parent)
    if problems:
        fail("scenarios are not ready; run `pg sim check` first:\n  " + "\n  ".join(problems))
    named = _pairs(copies, "--copy")
    if len(named) != 2:
        fail("give exactly two copies: incumbents and leaders")
    p = _plan(repo, plan)
    tested = {c.get("vendor") for c in p.candidates}
    jsvc, _, jmodel = judge_spec.partition(":")
    judge = {"eval": {"service": jsvc, **({"model": jmodel} if jmodel else {})},
             "transcription": {"service": transcriber}}
    try:
        manifest = write_suite(found, named, Path(out), tested_vendors=tested,
                               voice=_svc(voice), judge=judge, runs=runs,
                               line_filter=not no_line_filter,
                               clips_root=Path(scenarios_path).parent)
    except SuiteError as exc:
        fail(str(exc))
    say(f"wrote {manifest} ({len(found)} scenarios x {runs} runs x {len(named)} copies)")
    say("Run it with PG_MOCK_TOOLS=1 and the network guard on, from that folder:")
    say(f"  PG_MOCK_TOOLS=1 PG_SIM_ALLOW=$(pg sim allow-hosts) PG_SIM_ESCAPES=escapes.jsonl "
        f"uv run pipecat eval suite {manifest.name}")


@sim.command("compare")
@click.option("--scenarios", "scenarios_path", required=True,
              type=click.Path(exists=True, dir_okay=False))
@click.option("--copy", "copies", multiple=True, required=True,
              help="NAME=results (results.jsonl, a runs dir, or the common format), "
                   "incumbents first.")
@click.option("--export", "exports", multiple=True, help="NAME=export dir written by that "
              "copy during the run (voice-to-voice latency, barge-in recovery).")
@click.option("--stack", "stacks", multiple=True, help="NAME=what the copy runs, for the "
              "report, e.g. leaders=\"new TTS + new STT\".")
@click.option("--escapes", "escapes", multiple=True, help="NAME=escapes.jsonl from the guard.")
@click.option("--mocks", "mocks_path", required=True, type=click.Path(exists=True,
                                                                     dir_okay=False),
              help="mocks.json from `pg sim mocks`.")
@click.option("--runner", default="Pipecat Evals in audio mode", show_default=True)
@click.option("--voice-vendor", default="kokoro", show_default=True)
@click.option("--path", "repo", default=".", type=click.Path(exists=True, file_okay=False))
@click.option("--plan", type=click.Path(exists=True, dir_okay=False))
@click.option("--tts-judge", "tts_model", help="Audio judge for TTS errors in context (M5), "
              "run over each call's recording.")
@click.option("--tts-judge-cmd")
@click.option("--tts-judge-replay", type=click.Path(exists=True, dir_okay=False))
@click.option("--seed", default=7, show_default=True)
@click.option("--sample", is_flag=True, help="Mark the report as sample data.")
@click.option("--out", default="pg-out", show_default=True, type=click.Path(file_okay=False))
def sim_compare(scenarios_path, copies, exports, stacks, escapes, mocks_path, runner,
                voice_vendor, repo, plan, tts_model, tts_judge_cmd, tts_judge_replay, seed,
                sample, out):
    """Compare the two copies on M1 to M6; write sim.json and Simulation.html.
    Exits 1 if a call reached a live system or a tool is not mocked."""
    from .report.simulation import render_simulation  # noqa: PLC0415
    from .sim import results as res  # noqa: PLC0415
    from .sim import scenarios as sc  # noqa: PLC0415
    from .sim.compare import Copy, compare  # noqa: PLC0415
    from .sim.mocks import Tool  # noqa: PLC0415

    named = _pairs(copies, "--copy")
    if len(named) != 2:
        fail("give exactly two copies: incumbents and leaders")
    ex, st, es = _pairs(exports, "--export"), _pairs(stacks, "--stack"), _pairs(escapes,
                                                                             "--escapes")
    p = _plan(repo, plan)
    tested = {c.get("vendor") for c in p.candidates}
    if voice_vendor.lower() in tested:
        fail(f"the simulator voice is from {voice_vendor}, a vendor under test")
    judge = None
    if tts_model or tts_judge_replay:
        from .tts.judge import vendor_of  # noqa: PLC0415

        judge = _judge(tts_model, tts_judge_cmd, tts_judge_replay)
        if vendor_of(judge.model) in tested:
            fail(f"the TTS judge {judge.model} is from a vendor under test")
    scenarios = sc.load(Path(scenarios_path))
    built = []
    for name, path in named.items():
        try:
            rows = res.load(Path(path), name)
        except (FileNotFoundError, KeyError, ValueError) as exc:
            fail(f"{name}: cannot read results: {exc}")
        timing = res.timings(Path(ex[name])) if name in ex else {}
        tts_errors = None
        if judge is not None:
            from .tts.judge import judge_clip  # noqa: PLC0415

            tts_errors = 0
            for r in rows:
                if r.recording and Path(r.recording).exists():
                    v = judge_clip(judge, Path(r.recording), r.agent_text,
                                   f"{name}|{r.scenario}|{r.run}", repeats=3)
                    tts_errors += bool(v.error)
        built.append(Copy(name, st.get(name, name), rows, timing,
                          res.read_escapes(Path(es[name]) if name in es else None), tts_errors))
    mocks = [Tool(**t) for t in json.loads(Path(mocks_path).read_text())]
    summary = compare(built, scenarios, mocks, runner=runner, voice_vendor=voice_vendor,
                      seed=seed, context={"customer": p.agent.get("customer"),
                                          "agent": p.agent.get("name")})
    summary["sample"] = sample
    out_dir = Path(out)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "sim.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2))
    (out_dir / "Simulation.html").write_text(render_simulation(summary, _available(out_dir)))
    for r in summary["rows"]:
        say(f"{r['measure']}: {r['result']}")
    say(f"broken flows {summary['broken_flows']} · escapes {summary['escapes']} · tools "
        f"mocked {summary['mocks']['mocked']} of {summary['mocks']['total']}")
    say(f"\nreport: {out_dir / 'Simulation.html'}")
    if summary["escapes"] or summary["mocks"]["mocked"] < summary["mocks"]["total"]:
        fail("a simulated call reached, or could reach, a live system; the run does not count")


# --- Stages 6 and 7: shadow, canary, latency, scorecards ------------------------------------

@main.group()
def live() -> None:
    """Live views from scorecards.jsonl and shadow.jsonl (Stages 6 and 7)."""


def _live_ctx(p) -> dict:
    return {"customer": p.agent.get("customer"), "agent": p.agent.get("name")}


def _cards(path):
    from .live.records import RecordError, load_scorecards  # noqa: PLC0415

    try:
        return load_scorecards(Path(path))
    except (RecordError, ValueError) as exc:
        fail(str(exc))


def _write(out, name, html, data=None, stem=None):
    out_dir = Path(out)
    out_dir.mkdir(parents=True, exist_ok=True)
    if data is not None:
        (out_dir / f"{stem}.json").write_text(json.dumps(data, ensure_ascii=False, indent=2))
    (out_dir / name).write_text(html(_available(out_dir)))
    say(f"\nreport: {out_dir / name}")


_SC = click.option("--scorecards", "cards_path", required=True,
                   type=click.Path(exists=True, dir_okay=False))
_OUT = click.option("--out", default="pg-out", show_default=True,
                    type=click.Path(file_okay=False))
_SAMPLE = click.option("--sample", is_flag=True, help="Mark the report as sample data.")
_PATH = click.option("--path", "repo", default=".", type=click.Path(exists=True,
                                                                     file_okay=False))
_PLAN = click.option("--plan", type=click.Path(exists=True, dir_okay=False))


@live.command("shadow")
@click.option("--shadow", "shadow_path", required=True,
              type=click.Path(exists=True, dir_okay=False))
@_SC
@click.option("--key-limit", type=int, help="Concurrency limit on the shadow key.")
@click.option("--label", "labels", multiple=True, help="VENDOR=name shown in the report.")
@_PATH
@_PLAN
@_SAMPLE
@_OUT
def live_shadow(shadow_path, cards_path, key_limit, labels, repo, plan, sample, out):
    """Shadow gates; write shadow.json and Shadow.html. Exits 1 if a gate fails."""
    from .live.gates import shadow_summary  # noqa: PLC0415
    from .live.records import RecordError, load_shadow  # noqa: PLC0415
    from .report.live import render_shadow  # noqa: PLC0415

    p = _plan(repo, plan)
    try:
        shadow = load_shadow(Path(shadow_path))
    except (RecordError, ValueError) as exc:
        fail(str(exc))
    live_cards = [c for c in _cards(cards_path) if c["stage"] == "shadow"] or \
        _cards(cards_path)
    s = shadow_summary(shadow, live_cards, p.gates, key_limit)
    names = _pairs(labels, "--label")
    s.update(labels=[names.get(v, v) for v in s["vendors"]], context=_live_ctx(p),
             sample=sample)
    for r in s["rows"]:
        say(f"{r['gate']}: {r['result']}")
    say("canary may open" if s["open_canary"] else
        "canary stays closed" + ("" if s["enough"] else " (not enough shadow traffic yet)"))
    _write(out, "Shadow.html", lambda a: render_shadow(s, a), s, "shadow")
    if s["failed"]:
        fail("a shadow gate failed")


@live.command("canary")
@_SC
@click.option("--key", "route_key", default="pg_tts", show_default=True)
@click.option("--incumbent", required=True)
@click.option("--candidate", required=True)
@click.option("--arm", default="TTS", show_default=True)
@click.option("--outcome", help="The team's outcome value to watch, e.g. promise_to_pay.")
@click.option("--label", "labels", multiple=True, help="VENDOR=name shown in the report.")
@_PATH
@_PLAN
@_SAMPLE
@_OUT
def live_canary(cards_path, route_key, incumbent, candidate, arm, outcome, labels, repo, plan,
                sample, out):
    """Canary gates against control; write canary.json and Canary.html. Exits 1 on a failed
    gate, so a job can page the on-call engineer to revert."""
    from .live.gates import canary_summary  # noqa: PLC0415
    from .report.live import render_canary  # noqa: PLC0415

    p = _plan(repo, plan)
    s = canary_summary(_cards(cards_path), route_key, incumbent, candidate, p.gates, outcome)
    if not s["canary_calls"]:
        fail(f"no calls routed to {candidate} under {route_key}")
    names = _pairs(labels, "--label")
    s.update(incumbent_label=names.get(incumbent, incumbent),
             candidate_label=names.get(candidate, candidate), arm=arm,
             context=_live_ctx(p), sample=sample)
    for r in s["rows"]:
        say(f"{r['measure']}: {r['result']}")
    _write(out, "Canary.html", lambda a: render_canary(s, a), s, "canary")
    if s["failed"]:
        fail(f"canary gate failed: revert by setting {route_key} to {incumbent}")


@live.command("latency")
@_SC
@click.option("--role", "roles", multiple=True,
              help="STACK=incumbents|leaders, where STACK is tts_vendor+stt_vendor.")
@click.option("--label", "labels", multiple=True, help="STACK=name shown in the report.")
@click.option("--stage", "stages", multiple=True, help="Only calls from these stages.")
@_PATH
@_PLAN
@_SAMPLE
@_OUT
def live_latency(cards_path, roles, labels, stages, repo, plan, sample, out):
    """Latency by component and error rates; write latency.json and Latency.html."""
    from .live.gates import latency_summary  # noqa: PLC0415
    from .report.live import render_latency  # noqa: PLC0415

    p = _plan(repo, plan)
    cards = [c for c in _cards(cards_path) if not stages or c["stage"] in stages]
    s = latency_summary(cards, _pairs(labels, "--label"))
    rl = _pairs(roles, "--role")
    for x in s["stacks"]:
        if x["key"] in rl:
            x["role"] = rl[x["key"]]
    order = {"incumbents": 0, "leaders": 1}
    s["stacks"].sort(key=lambda x: order.get(x.get("role"), 2))
    hours = (max(c["_start"] for c in cards) - min(c["_start"] for c in cards)) / 3600 \
        if cards else 0
    s["filters"] = [f"Source: {', '.join(stages) if stages else 'all stages'}",
                    f"Last {hours:.0f} h", "Language: all", "Arm: TTS + STT"]
    s.update(context=_live_ctx(p), sample=sample)
    for x in s["stacks"]:
        v = next((c for c in x["components"] if c["field"] == "v2v_ms"), None)
        say(f"{x['label']}: {x['calls']} calls, V2V P50 {v['p50'] if v else '—'} ms")
    _write(out, "Latency.html", lambda a: render_latency(s, a), s, "latency")


@live.command("scorecard")
@click.argument("call_id")
@_SC
@_PATH
@_PLAN
@_SAMPLE
@_OUT
def live_scorecard(call_id, cards_path, repo, plan, sample, out):
    """Render one call's scorecard as Scorecard.html."""
    from .report.live import render_scorecard  # noqa: PLC0415

    card = next((c for c in _cards(cards_path) if c["call_id"] == call_id), None)
    if card is None:
        fail(f"no scorecard for {call_id}")
    p = _plan(repo, plan)
    _write(out, "Scorecard.html",
           lambda a: render_scorecard(card, a, _live_ctx(p), sample))


@main.group()
def route() -> None:
    """Check the routing config the canary hook reads."""


@route.command("check")
@click.option("--config", "config_path", required=True,
              type=click.Path(exists=True, dir_okay=False))
@click.option("--ids", default=10000, show_default=True, help="Synthetic call IDs to route.")
def route_check(config_path, ids):
    """Route synthetic call IDs through the hook and check the share is within 1 point."""
    import importlib.util  # noqa: PLC0415

    hook = Path(__file__).resolve().parents[2] / "skill/recipes/pipecat/routing_hook.py"
    spec = importlib.util.spec_from_file_location("pg_routing_hook", hook)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    r = mod.Router(config_path)
    cfg = r.config()
    picks = [r.choose(f"call-{i:06d}", {}) for i in range(ids)]
    got = picks.count(cfg["candidate"]) / ids
    target = 0.0 if cfg.get("force") == cfg["incumbent"] else \
        1.0 if cfg.get("force") == cfg["candidate"] else float(cfg["share"])
    say(f"{cfg['key']}: {got * 100:.2f}% of {ids:,} calls on {cfg['candidate']} "
        f"(target {target * 100:.0f}%)")
    if abs(got - target) > 0.01:
        fail("share is more than 1 point from the target")


@main.group()
def report() -> None:
    """Re-render reports from saved results."""


@report.command("stt")
@click.option("--out", default="pg-out", type=click.Path(exists=True, file_okay=False))
def report_stt(out):
    from .report.stt import render_stt  # noqa: PLC0415

    out_dir = Path(out)
    summary = json.loads((out_dir / "stt.json").read_text())
    (out_dir / "OfflineSTT.html").write_text(render_stt(summary, _available(out_dir)))
    say(f"report: {out_dir / 'OfflineSTT.html'}")


@report.command("tts")
@click.option("--out", default="pg-out", type=click.Path(exists=True, file_okay=False))
def report_tts(out):
    from .report.tts import render_tts  # noqa: PLC0415

    out_dir = Path(out)
    summary = json.loads((out_dir / "tts.json").read_text())
    (out_dir / "OfflineTTS.html").write_text(render_tts(summary, _available(out_dir)))
    say(f"report: {out_dir / 'OfflineTTS.html'}")

if __name__ == "__main__":
    main()
