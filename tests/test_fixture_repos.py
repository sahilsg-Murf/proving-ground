"""M2 test: the analyser finds 100% of seeded faults, with no extras and no false 'fixed'."""

from __future__ import annotations

import builtins
import json
from pathlib import Path

import pytest
import yaml

from proving_ground.setup.engine import CHECKS
from proving_ground.setup.run import run_setup

from .conftest import EXPECTED

PAIRS = [("pipecat_seeded", "pipecat_clean"), ("livekit_seeded", "livekit_clean")]


def _source(service_id: str) -> str:
    return "plan" if service_id.split(":", 2)[2].startswith("plan:") else "code"


def _check_keys(result: dict, statuses=("fail", "decide")) -> set[tuple]:
    return {
        (r["service"].split(":")[0], r["service"].split(":")[1], _source(r["service"]),
         r["check"], r["status"])
        for r in result["results"] if r["status"] in statuses
    }


def _finding_keys(result: dict) -> set[tuple]:
    out = set()
    for f in result["findings"]:
        files = {loc["file"] for loc in f["locations"]} or {None}
        for file in files:
            out.add((f["code"], file))
    return out


def _expected(name: str) -> dict:
    return yaml.safe_load((EXPECTED / f"{name}.yaml").read_text())


@pytest.mark.parametrize("seeded,_", PAIRS)
def test_every_seeded_check_fault_is_found_and_nothing_else(fixture_repo, seeded, _):
    result = run_setup(fixture_repo(seeded))
    want = {(c["arm"], c["vendor"], c["source"], c["check"], c["status"])
            for c in _expected(seeded)["checks"]}
    got = _check_keys(result)
    assert want - got == set(), f"missed seeded faults: {sorted(want - got)}"
    assert got - want == set(), f"unexpected failures: {sorted(got - want)}"


@pytest.mark.parametrize("seeded,_", PAIRS)
def test_every_seeded_repo_finding_is_found_and_nothing_else(fixture_repo, seeded, _):
    result = run_setup(fixture_repo(seeded))
    want = {(f["code"], f.get("file")) for f in _expected(seeded)["findings"]}
    got = _finding_keys(result)
    assert want - got == set(), f"missed findings: {sorted(want - got)}"
    assert got - want == set(), f"unexpected findings: {sorted(got - want)}"


@pytest.mark.parametrize("_,clean", PAIRS)
def test_clean_twin_has_no_failures_decisions_or_warnings(fixture_repo, _, clean):
    result = run_setup(fixture_repo(clean))
    assert _check_keys(result) == set()
    assert [f for f in result["findings"] if f["severity"] != "info"] == []


@pytest.mark.parametrize("seeded,clean", PAIRS)
def test_fixed_is_claimed_exactly_for_seeded_failures_that_now_pass(fixture_repo, seeded, clean):
    before = run_setup(fixture_repo(seeded))
    after = run_setup(fixture_repo(clean), baseline=before["results"])
    seeded_fails = {k[:4] for k in _check_keys(before, ("fail",))}
    fixed = {k[:4] for k in _check_keys(after, ("fixed",))}
    assert fixed == seeded_fails


@pytest.mark.parametrize("seeded,_", PAIRS)
def test_no_false_fixed_when_nothing_changed(fixture_repo, seeded, _):
    repo = fixture_repo(seeded)
    first = run_setup(repo)
    again = run_setup(repo, baseline=first["results"])
    assert not [r for r in again["results"] if r["status"] == "fixed"]


def test_every_check_has_a_seeded_fixture_that_trips_it(fixture_repo):
    """CLAUDE.md: a new check carries a fixture that fails without it."""
    tripped = set()
    for seeded, _ in PAIRS:
        tripped |= {k[3] for k in _check_keys(run_setup(fixture_repo(seeded)))}
    # These two have no fixture seed yet; test_checks.py trips them directly.
    always_runtime = {"stt.connection", "stt.region"}
    all_checks = {cid for arm in CHECKS.values() for cid, _, _ in arm}
    missing = all_checks - tripped - always_runtime
    assert missing == set(), f"checks with no seeded fixture: {sorted(missing)}"


@pytest.mark.parametrize("name", ["pipecat_seeded", "pipecat_clean"])
def test_env_files_are_never_opened(fixture_repo, monkeypatch, name):
    repo = fixture_repo(name)
    assert (repo / ".env").exists()
    real_open = builtins.open
    real_read_text = Path.read_text

    def guarded_open(file, *a, **k):
        assert not Path(str(file)).name.startswith(".env"), f"opened {file}"
        return real_open(file, *a, **k)

    def guarded_read_text(self, *a, **k):
        assert not self.name.startswith(".env"), f"read {self}"
        return real_read_text(self, *a, **k)

    monkeypatch.setattr(builtins, "open", guarded_open)
    monkeypatch.setattr(Path, "read_text", guarded_read_text)
    result = run_setup(repo)
    assert "PLANTED_ENV_VALUE" not in json.dumps(result, default=str)


@pytest.mark.parametrize("name", ["pipecat_seeded", "livekit_seeded"])
def test_hardcoded_secret_value_never_reported(fixture_repo, name):
    result = run_setup(fixture_repo(name))
    text = json.dumps(result, default=str)
    assert "fixture_not_a_real_key" not in text
