import re

from click.testing import CliRunner

from proving_ground import cli
from proving_ground.report.setup import render_setup
from proving_ground.setup.run import run_setup

from .conftest import ROOT


def test_setup_report_matches_mock_structure(fixture_repo):
    html = render_setup(run_setup(fixture_repo("pipecat_seeded")))
    mock = (ROOT / "docs" / "report-mocks" / "SetupCheck.html").read_text()
    for needle in ("Stage 1 · Setup: keys and vendor checks before any test", "Conclusion",
                   "Provider keys", "Entering a key", "TTS setup", "STT setup",
                   "Fixes and decisions", 'class="chip'):
        assert needle in html, needle
        assert needle in mock, f"mock lacks {needle!r}; update the mock in the same change"
    # Same stylesheet as the mocks
    for rule in (".t{width:100%", ".chip{display:inline-block", ".ok{background:#E6EDFD"):
        assert rule in html and rule in mock


def test_report_escapes_repo_content(fixture_repo):
    repo = fixture_repo("pipecat_clean")
    toml = repo / "proving-ground.toml"
    toml.write_text(toml.read_text().replace('customer = "Lending Co."',
                                             'customer = "<script>alert(1)</script>"'))
    html = render_setup(run_setup(repo))
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html


def test_report_has_no_prices(fixture_repo):
    html = render_setup(run_setup(fixture_repo("pipecat_seeded")))
    text = re.sub(r"<[^>]+>", " ", html)
    assert not re.search(r"\$\s?\d|₹\s?\d|\bprice\b|\bcost\b", text, re.I)


def test_cli_setup_check_writes_report_and_exits_nonzero_on_fail(fixture_repo, tmp_path,
                                                                pg_home):
    out = tmp_path / "out"
    r = CliRunner().invoke(cli.main, ["setup", "check", str(fixture_repo("livekit_seeded")),
                                      "--no-keys", "--out", str(out)])
    assert r.exit_code == 1, r.output
    assert (out / "SetupCheck.html").exists() and (out / "setup.json").exists()
    assert "Fixes and decisions" in (out / "SetupCheck.html").read_text()
    r = CliRunner().invoke(cli.main, ["setup", "check", str(fixture_repo("livekit_clean")),
                                      "--no-keys", "--out", str(out)])
    assert r.exit_code == 0, r.output


def test_cli_inspect_prints_stack_map(fixture_repo):
    r = CliRunner().invoke(cli.main, ["setup", "inspect", str(fixture_repo("livekit_seeded"))])
    assert r.exit_code == 0
    assert "## Stack map" in r.output and "agent/main.py" in r.output
    assert "Look-alike agent code" in r.output
