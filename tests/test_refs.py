import json
import sys
import textwrap

import pytest

from proving_ground.export import load_turns
from proving_ground.refs.model import RefsError, RefsMeta, load_refs
from proving_ground.refs.pipeline import (
    build_job,
    check_refs,
    plan_teachers,
    run_pipeline,
)

from .conftest import ROOT

GOLDEN = ROOT / "tests" / "fixtures" / "stt" / "golden"


def test_a_tested_vendor_never_teaches_or_judges():
    tp = plan_teachers(["azure:mai", "murf:finch-indic", "google:gemini"], "murf:judge",
                       {"murf", "sarvam"}, judge_fallbacks=["sarvam:x", "google:gemini"])
    assert tp.teachers == ["azure:mai", "google:gemini"]
    assert tp.judge == "google:gemini"
    assert tp.reduced and tp.usable
    assert any("murf:finch-indic" in x for x in tp.excluded)
    assert any("murf:judge" in x for x in tp.excluded)


def test_no_teacher_left_refuses(tmp_path):
    tp = plan_teachers(["murf:finch"], "murf:judge", {"murf"})
    assert not tp.usable
    with pytest.raises(RefsError, match="no teacher or judge"):
        run_pipeline({"out": str(tmp_path / "r.jsonl")}, tp, cmd="true")


def test_needs_a_pipeline_command(tmp_path, monkeypatch):
    monkeypatch.delenv("PG_REFS_CMD", raising=False)
    tp = plan_teachers(["azure:mai"], "google:gemini", set())
    with pytest.raises(RefsError, match="PG_REFS_CMD"):
        run_pipeline({"out": str(tmp_path / "r.jsonl")}, tp)


FAKE_PIPELINE = textwrap.dedent("""
    import json, sys, pathlib
    job = json.load(sys.stdin)
    out = pathlib.Path(job["out"])
    rows = [{"utterance_id": u["utterance_id"], "text": "x", "status": "kept"}
            for u in job["utterances"]]
    out.write_text("".join(json.dumps(r) + "\\n" for r in rows))
    meta = {"teachers": job["teachers"] + EXTRA, "judge": job["judge"]}
    out.with_name(out.stem + ".meta.json").write_text(json.dumps(meta))
""")


def _fake(tmp_path, extra):
    script = tmp_path / "fake_pipeline.py"
    script.write_text("EXTRA = " + json.dumps(extra) + "\n" + FAKE_PIPELINE)
    return f"{sys.executable} {script}"


def test_pipeline_wrapper_runs_command_and_records_exclusions(tmp_path):
    turns = load_turns(GOLDEN / "export")
    tp = plan_teachers(["azure:mai", "murf:finch"], "google:gemini", {"murf"})
    job = build_job(turns, GOLDEN / "export", tp, tmp_path / "refs.jsonl")
    # Only caller turns with a caller channel are sent; c-1003 is mixed only.
    assert {u["utterance_id"] for u in job["utterances"]} == {
        "c-1001:0", "c-1001:2", "c-1001:4", "c-1002:0", "c-1002:2", "c-1002:3"}
    refs, meta = run_pipeline(job, tp, cmd=_fake(tmp_path, []))
    assert len(refs) == 6
    saved = json.loads((tmp_path / "refs.meta.json").read_text())
    assert any("murf:finch" in x for x in saved["excluded"]) and saved["reduced"]


def test_pipeline_that_uses_an_unplanned_model_is_rejected(tmp_path):
    turns = load_turns(GOLDEN / "export")
    tp = plan_teachers(["azure:mai"], "google:gemini", {"murf"})
    job = build_job(turns, GOLDEN / "export", tp, tmp_path / "refs.jsonl")
    with pytest.raises(RefsError, match="outside the plan"):
        run_pipeline(job, tp, cmd=_fake(tmp_path, ["murf:finch"]))


def test_check_refs_flags_a_candidate_teacher():
    refs, meta = load_refs(GOLDEN / "refs" / "refs.jsonl")
    turns = load_turns(GOLDEN / "export")
    assert check_refs(refs, meta, turns, {"murf", "sarvam", "deepgram"}) == []
    bad = RefsMeta(teachers=["sarvam:saarika"], judge="google:gemini")
    problems = check_refs(refs, bad, turns, {"sarvam"})
    assert problems and "sarvam" in problems[0]


def test_refs_rows_are_validated(tmp_path):
    path = tmp_path / "refs.jsonl"
    path.write_text(json.dumps({"utterance_id": "a:0", "text": "x", "status": "maybe"}) + "\n")
    with pytest.raises(RefsError, match="status"):
        load_refs(path)
    path.write_text(json.dumps({"utterance_id": "s:0", "text": "x", "kind": "synthetic"}) + "\n")
    with pytest.raises(RefsError, match="audio"):
        load_refs(path)


def test_refs_check_cli():
    from click.testing import CliRunner

    from proving_ground import cli

    r = CliRunner().invoke(cli.main, ["refs", "check", str(GOLDEN / "export"), "--refs",
                                      str(GOLDEN / "refs" / "refs.jsonl"), "--path",
                                      str(GOLDEN)])
    assert r.exit_code == 0, r.output
    assert "dropped 1" in r.output and "synthetic 1" in r.output
