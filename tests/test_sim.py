import json
import math
import random
import shutil
import socket
import struct
import sys
from html import unescape
from statistics import NormalDist

import pytest
import yaml
from click.testing import CliRunner

from proving_ground import cli
from proving_ground.sim import scenarios as sc
from proving_ground.sim.line import line_filter
from proving_ground.sim.mocks import scan
from proving_ground.sim.pipecat_evals import SuiteError, write_suite
from proving_ground.sim.power import calls_needed, detectable_gap
from proving_ground.sim.results import CallResult, from_pipecat, read_escapes

from .conftest import ROOT

GOLDEN = ROOT / "tests" / "fixtures" / "sim" / "golden"
REPOS = ROOT / "tests" / "fixtures" / "repos"
RECIPES = ROOT / "skill" / "recipes" / "sim"
MOCK = ROOT / "docs" / "report-mocks" / "Simulation.html"
EXPECTED = yaml.safe_load((GOLDEN.parent / "golden_expected.yaml").read_text())


def mocks_json(tmp_path, repo="pipecat_clean"):
    path = tmp_path / f"{repo}.mocks.json"
    CliRunner().invoke(cli.main, ["sim", "mocks", str(REPOS / repo), "--out", str(path)])
    return path


def compare(tmp_path, *extra, results=None, mocks=None):
    out = tmp_path / "out"
    r = results or GOLDEN / "runs"
    args = ["sim", "compare", "--path", str(GOLDEN), "--scenarios",
            str(GOLDEN / "scenarios.yaml"), "--copy", f"incumbents={r}", "--copy",
            f"leaders={r}", "--export", f"incumbents={GOLDEN / 'exports' / 'incumbents'}",
            "--export", f"leaders={GOLDEN / 'exports' / 'leaders'}", "--stack",
            "incumbents=Cartesia + Deepgram", "--stack", "leaders=Falcon + Finch",
            "--mocks", str(mocks or mocks_json(tmp_path)), "--tts-judge", "google:gemini",
            "--tts-judge-replay", str(GOLDEN / "tts_judge.jsonl"), "--sample",
            "--out", str(out), *extra]
    return CliRunner().invoke(cli.main, args), out


# --- power ------------------------------------------------------------------------------

def test_power_matches_closed_form_and_appendix_d():
    z = NormalDist().inv_cdf(0.95) + NormalDist().inv_cdf(0.8)
    for n, points in ((180, 8), (500, 5), (1000, 3), (2800, 2)):
        d = detectable_gap(n, 0.9)
        assert d == pytest.approx(z * math.sqrt(2 * 0.09 / n))
        assert round(d * 100) == points
    assert calls_needed(0.02, 0.9) == pytest.approx(2800, rel=0.01)
    assert detectable_gap(0) is None


def test_power_detects_its_gap_about_80_percent_of_the_time():
    # Simulated runs with completion rates d apart around p: a one-sided z-test finds the
    # gap in about 80% of them, the power the closed form assumes.
    rng = random.Random(3)  # noqa: S311
    n, p = 180, 0.9
    d = detectable_gap(n, p)
    z95 = NormalDist().inv_cdf(0.95)
    hits = 0
    for _ in range(2000):
        a = sum(rng.random() < p - d / 2 for _ in range(n)) / n
        b = sum(rng.random() < p + d / 2 for _ in range(n)) / n
        pool = (a + b) / 2
        se = math.sqrt(2 * pool * (1 - pool) / n) or 1
        hits += (b - a) / se > z95
    assert 0.74 < hits / 2000 < 0.86


def test_power_cli():
    r = CliRunner().invoke(cli.main, ["sim", "power", "--calls", "180", "--gap", "2"])
    assert "about 7.9 points" in r.output and "2,783" in r.output


# --- line filter ------------------------------------------------------------------------

def _tone(f, rate=16000, s=0.5, amp=8000):
    n = int(rate * s)
    return struct.pack(f"<{n}h", *(int(amp * math.sin(2 * math.pi * f * i / rate))
                                   for i in range(n)))


def _rms(b):
    n = len(b) // 2
    v = struct.unpack(f"<{n}h", b)[n // 4:]
    return math.sqrt(sum(x * x for x in v) / len(v))


def test_line_filter_is_a_phone_line():
    out = line_filter(_tone(1000), 16000)
    assert len(out) // 2 == 4000  # 0.5 s at 8 kHz
    assert 0.9 < _rms(out) / _rms(_tone(1000)) < 1.1
    assert _rms(line_filter(_tone(100), 16000)) / _rms(_tone(100)) < 0.05
    assert _rms(line_filter(_tone(6000), 16000)) / _rms(_tone(6000)) < 0.15
    from proving_ground.export.audio import MULAW
    levels = set(MULAW)
    n = len(out) // 2
    assert set(struct.unpack(f"<{n}h", out)) <= levels  # carried through G.711 mu-law


# --- scenarios ---------------------------------------------------------------------------

def test_scenario_drafts_are_seeded_and_match_the_call_mix(tmp_path):
    a = sc.draft(GOLDEN / "export", n=10, seed=7, recorded_share=0.3)
    b = sc.draft(GOLDEN / "export", n=10, seed=7, recorded_share=0.3)
    c = sc.draft(GOLDEN / "export", n=10, seed=8, recorded_share=0.3)
    assert [s.to_json() for s in a] == [s.to_json() for s in b]
    assert [s.source_call for s in a] != [s.source_call for s in c]
    langs = sorted(s.language for s in a)
    assert langs.count("hi") == 3 and langs.count("mixed") == 3 and langs.count("en") == 4
    assert sum(bool(s.recorded_turns) for s in a) == EXPECTED["scenarios"]["recorded"]
    barge = {"c-3003", "c-3006", "c-3010"}
    assert all(s.persona_kind == "interrupting" for s in a if s.source_call in barge)
    assert all(s.goal == sc.TODO and not s.approved for s in a)
    # Account numbers in hints are masked.
    assert not any("9876543210" in json.dumps(s.hints) or "98765 43210" in json.dumps(s.hints)
                   for s in a)


def test_scenario_file_round_trips_and_clips_are_line_filtered(tmp_path):
    drafts = sc.draft(GOLDEN / "export", n=10, seed=7)
    assert sc.cut_audio(GOLDEN / "export", drafts, tmp_path) == 6
    sc.write(tmp_path / "scenarios.yaml", drafts, 7, "export")
    again = sc.load(tmp_path / "scenarios.yaml")
    assert [s.to_json() for s in again] == [s.to_json() for s in drafts]
    from proving_ground.export.audio import read_wav
    clip = read_wav(tmp_path / drafts[0].recorded_turns[0]["audio"])
    assert clip.sample_rate == 8000
    assert drafts[0].recorded_turns[0]["text_source"] == "production_stt"


def test_check_refuses_unwritten_or_unapproved_scenarios(tmp_path):
    drafts = sc.draft(GOLDEN / "export", n=4, seed=7, recorded_share=0)
    problems = sc.check(drafts, tmp_path)
    assert any("goal is not written" in p for p in problems)
    assert any("not approved" in p for p in problems)
    r = CliRunner().invoke(cli.main, ["sim", "check", str(GOLDEN / "scenarios.yaml")])
    assert r.exit_code == 0 and "ready" in r.output


def test_scenarios_cli_writes_a_draft(tmp_path):
    r = CliRunner().invoke(cli.main, ["sim", "scenarios", str(GOLDEN / "export"), "--n", "10",
                                      "--out", str(tmp_path)])
    assert r.exit_code == 0, r.output
    assert (tmp_path / "scenarios.yaml").exists() and "approved: true" in r.output


# --- Pipecat Evals suite ------------------------------------------------------------------

def test_suite_files_follow_pipecat_evals_format(tmp_path):
    found = sc.load(GOLDEN / "scenarios.yaml")
    voice, judge = {"service": "kokoro", "voice": "hf_alpha"}, {
        "eval": {"service": "ollama", "model": "gemma4:12b"},
        "transcription": {"service": "moonshine"}}
    m = write_suite(found, {"incumbents": "a/bot.py", "leaders": "b/bot.py"}, tmp_path,
                    tested_vendors={"murf", "cartesia"}, voice=voice, judge=judge,
                    clips_root=GOLDEN)
    manifest = yaml.safe_load(m.read_text())
    assert manifest["repeat"] == 3 and [e["name"] for e in manifest["suite"]] == [
        "incumbents", "leaders"]
    assert manifest["suite"][0]["scenarios"] == [s.id for s in found]
    rec = yaml.safe_load((tmp_path / "scenarios" / "s-001.yaml").read_text())
    turns = rec["scenarios"][0]["turns"]
    assert all("audio" in t and (tmp_path / "scenarios" / t["audio"]).exists() for t in turns)
    assert turns[-1]["expect"][0]["eval"] == found[0].success
    simf = yaml.safe_load((tmp_path / "scenarios" / "s-004.yaml").read_text())
    s4 = simf["scenarios"][0]
    assert s4["goal"] and s4["success"] and "persona" in s4
    assert simf["user"]["speech"] == {"factory": "sim_voice.line_filtered", "inner": voice}
    # Same input, same files.
    again = tmp_path / "again"
    write_suite(found, {"incumbents": "a/bot.py", "leaders": "b/bot.py"}, again,
                tested_vendors=set(), voice=voice, judge=judge, clips_root=GOLDEN)
    for p in (tmp_path / "scenarios").glob("*.yaml"):
        assert p.read_text() == (again / "scenarios" / p.name).read_text()


def test_simulator_voice_or_judge_from_a_tested_vendor_is_refused(tmp_path):
    found = sc.load(GOLDEN / "scenarios.yaml")
    judge = {"eval": {"service": "ollama"}}
    with pytest.raises(SuiteError, match="vendor under test"):
        write_suite(found, {"a": "a.py", "b": "b.py"}, tmp_path, tested_vendors={"cartesia"},
                    voice={"factory": "voices.cartesia_voice", "vendor": "cartesia"},
                    judge=judge)
    with pytest.raises(SuiteError, match="judge"):
        write_suite(found, {"a": "a.py", "b": "b.py"}, tmp_path, tested_vendors={"openai"},
                    voice={"service": "kokoro"}, judge={"eval": {"service": "openai"}})
    result, _ = compare(tmp_path, "--voice-vendor", "murf")
    assert result.exit_code == 1 and "vendor under test" in result.output


def test_suite_cli_needs_ready_scenarios(tmp_path):
    drafts = sc.draft(GOLDEN / "export", n=3, seed=7, recorded_share=0)
    sc.write(tmp_path / "scenarios.yaml", drafts, 7, "x")
    r = CliRunner().invoke(cli.main, ["sim", "suite", str(tmp_path / "scenarios.yaml"),
                                      "--copy", "a=a.py", "--copy", "b=b.py", "--path",
                                      str(GOLDEN), "--out", str(tmp_path / "p")])
    assert r.exit_code == 1 and "pg sim check" in r.output
    r = CliRunner().invoke(cli.main, ["sim", "suite", str(GOLDEN / "scenarios.yaml"),
                                      "--copy", "a=a.py", "--copy", "b=b.py", "--path",
                                      str(GOLDEN), "--out", str(tmp_path / "p")])
    assert r.exit_code == 0, r.output
    assert "PG_MOCK_TOOLS=1" in r.output and (tmp_path / "p" / "manifest.yaml").exists()


# --- results ingestion --------------------------------------------------------------------

def test_pipecat_results_are_split_by_copy_and_classified(tmp_path):
    rows = from_pipecat(GOLDEN / "runs", "leaders")
    assert len(rows) == 30 and {r.copy for r in rows} == {"leaders"}
    assert sum(r.completed for r in rows) == 27
    path = tmp_path / "results.jsonl"
    path.write_text("\n".join(json.dumps(x) for x in [
        {"name": "x", "scenario": "s/s", "kind": "simulation", "attempt": 1, "succeeded": False,
         "ended_by": "silence", "error": None, "messages": []},
        {"name": "x", "scenario": "t/t", "kind": "script", "attempt": 1, "passed": False,
         "error": "connect_failed: bot never came up", "messages": []},
        {"name": "x", "scenario": "u/u", "kind": "simulation", "attempt": 2, "succeeded": True,
         "ended_by": "end_call", "error": None, "messages": [
             {"role": "assistant", "content": "माफ़ कीजिए, फिर से बोलिए?"}]}]))
    a, b, c = from_pipecat(path, "x")
    assert a.broken and a.completed is None and b.broken and b.completed is None
    assert not c.broken and c.completed and c.repair_turns == 1


def test_common_format_is_accepted(tmp_path):
    p = tmp_path / "common.jsonl"
    p.write_text(json.dumps({"copy": "leaders", "scenario": "s-001", "run": 1,
                             "completed": True, "messages": []}) + "\n")
    from proving_ground.sim.results import load
    (r,) = load(p, "leaders")
    assert isinstance(r, CallResult) and r.completed and not r.broken


# --- the comparison -----------------------------------------------------------------------

def test_golden_numbers_match_hand_calculation(tmp_path):
    result, out = compare(tmp_path)
    assert result.exit_code == 0, result.output
    s = json.loads((out / "sim.json").read_text())
    rows = {r["measure"]: r for r in s["rows"]}
    c = rows["Task completion"]
    exp = EXPECTED["completion"]
    assert (c["a"], c["b"]) == (pytest.approx(exp["incumbents"]), pytest.approx(exp["leaders"]))
    assert c["detect"] == pytest.approx(exp["detect"], abs=1e-5) and c["result"] == exp["result"]
    h = rows["Hard callers, completion"]
    exp = EXPECTED["hard_completion"]
    assert h["a"] == pytest.approx(exp["incumbents"], abs=1e-5)
    assert h["b"] == pytest.approx(exp["leaders"], abs=1e-5)
    assert h["detect"] == pytest.approx(exp["detect"], abs=1e-5) and h["result"] == exp["result"]
    for key, measure in (("v2v_p90", "Voice-to-voice latency, P90"),
                         ("recovery_p90", "Recovery after barge-in, P90")):
        r, exp = rows[measure], EXPECTED[key]
        assert (r["a"], r["b"], r["result"]) == (exp["incumbents"], exp["leaders"], exp["result"])
    r = rows["Repair turns per call"]
    assert r["a"] == pytest.approx(EXPECTED["repair_per_call"]["incumbents"], abs=1e-5)
    assert r["b"] == pytest.approx(EXPECTED["repair_per_call"]["leaders"], abs=1e-5)
    t = rows["TTS errors flagged by the judge"]
    assert (t["a"], t["b"]) == (3, 1)
    assert s["broken_flows"] == 0 and s["escapes"] == 0
    assert s["mocks"]["mocked"] == s["mocks"]["total"] == 2
    assert s["caller_audio"]["recorded_share"] == pytest.approx(0.3)
    assert s["safe_for_shadow"] is True


def test_comparison_is_reproducible(tmp_path):
    _, out1 = compare(tmp_path / "a")
    _, out2 = compare(tmp_path / "b")
    assert (out1 / "sim.json").read_text() == (out2 / "sim.json").read_text()


def test_report_matches_mock_structure(tmp_path):
    _, out = compare(tmp_path)
    html = unescape((out / "Simulation.html").read_text())
    mock = unescape(MOCK.read_text())
    for needle in ("Stage 5 · Simulation: the whole agent on the chosen stack", "Conclusion",
                   "Two copies of the agent: incumbents (", "scenarios from the team's call mix",
                   "synthetic calls per copy, tools mocked", "No broken flows",
                   "Broken flows", "Smallest detectable gap", "Tools mocked",
                   "No call reached a live system", "Caller audio", "30% recorded",
                   "Rest synthetic; 8 kHz line filter", "Incumbent stack against leaders' stack",
                   "Simulator voice from a vendor outside the test", "Runner: Pipecat Evals",
                   "Measure", "Incumbents", "Leaders", "Difference", "Detectable at",
                   "Task completion", "Voice-to-voice latency, P90",
                   "Recovery after barge-in, P90", "Repair turns per call",
                   "TTS errors flagged by the judge", "Hard callers, completion",
                   "No gap detected", "Faster", "Too few calls", "Info",
                   "What a bigger run could detect", "Calls per copy", "Smallest gap",
                   "At the task completion this run saw", "Judge variance widens every figure",
                   "Safe to move to shadow", "does not prove the stacks equal within 2 points"):
        assert needle in html, needle
        assert needle in mock, f"mock lacks {needle!r}; update the mock in the same change"
    assert "Sample data" in html


def test_report_has_no_prices(tmp_path):
    import re
    _, out = compare(tmp_path)
    text = re.sub(r"<[^>]+>", " ", (out / "Simulation.html").read_text())
    assert not re.search(r"\$\s?\d|\bprice\b|\bcost\b|per minute|credit", text, re.I)


def test_a_broken_flow_blocks_shadow(tmp_path):
    rows = [json.loads(x) for x in next((GOLDEN / "runs").rglob("results.jsonl"))
            .read_text().splitlines()]
    rows[40]["ended_by"], rows[40]["succeeded"] = "silence", False
    path = tmp_path / "results.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))
    result, out = compare(tmp_path, results=path)
    s = json.loads((out / "sim.json").read_text())
    assert s["broken_flows"] == 1 and s["safe_for_shadow"] is False
    assert s["broken_detail"][0]["ended_by"] == "silence"
    assert "Do not move to shadow" in (out / "Simulation.html").read_text()


def test_unmocked_tools_fail_the_run(tmp_path):
    result, out = compare(tmp_path, mocks=mocks_json(tmp_path, "pipecat_seeded"))
    assert result.exit_code == 1 and "live system" in result.output
    s = json.loads((out / "sim.json").read_text())
    assert s["mocks"]["mocked"] == 0 and s["safe_for_shadow"] is False


# --- mock coverage ------------------------------------------------------------------------

def test_mock_coverage_on_fixture_repos(tmp_path):
    def names(repo):
        return {t.name: t.mocked for t in scan(REPOS / repo)}
    assert names("pipecat_clean") == {"collect_payment": True, "send_sms": True}
    assert names("livekit_clean") == {"raise_ticket": True}
    # Commented-out imports are not a flag.
    assert names("pipecat_seeded") == {"collect_payment": False, "send_sms": False}
    assert names("livekit_seeded") == {"raise_ticket": False}
    r = CliRunner().invoke(cli.main, ["sim", "mocks", str(REPOS / "pipecat_seeded"), "--out",
                                      str(tmp_path / "m.json")])
    assert r.exit_code == 1 and "PG_MOCK_TOOLS" in r.output


def test_mock_coverage_catches_one_new_unmocked_tool(tmp_path):
    repo = tmp_path / "repo"
    shutil.copytree(REPOS / "pipecat_clean", repo)
    init = repo / "tools" / "__init__.py"
    init.write_text(init.read_text().replace(
        '    llm.register_function("send_sms", send_sms)\n',
        '    llm.register_function("send_sms", send_sms)\n'
        '    llm.register_function("transfer_call", transfer_call)\n')
        + "\n\nasync def transfer_call(params):\n    raise NotImplementedError\n")
    tools = {t.name: t for t in scan(repo)}
    assert not tools["transfer_call"].mocked
    assert scan(repo, pure={"transfer_call"})[-1].how.startswith("approved")


def test_allow_hosts_come_from_the_check_data():
    r = CliRunner().invoke(cli.main, ["sim", "allow-hosts", "--path", str(GOLDEN)])
    hosts = r.output.strip().split(",")
    assert "api.deepgram.com" in hosts and "api.openai.com" in hosts
    assert any("murf" in h for h in hosts)


# --- the network guard: a simulated call never reaches a live system ---------------------

@pytest.fixture
def guard():
    sys.path.insert(0, str(RECIPES))
    import sim_guard
    yield sim_guard
    sim_guard.uninstall()
    sys.path.remove(str(RECIPES))


def test_guard_blocks_and_logs_any_host_off_the_list(guard, tmp_path):
    log = tmp_path / "escapes.jsonl"
    guard.install(["*.api.murf.ai", "api.deepgram.com"], str(log))
    with pytest.raises(guard.LiveSystemEscape):
        socket.getaddrinfo("crm.lendingco.example", 443)
    with pytest.raises(guard.LiveSystemEscape):
        socket.create_connection(("203.0.113.7", 443), timeout=1)
    rows = read_escapes(log)
    assert [r["host"] for r in rows] == ["crm.lendingco.example", "203.0.113.7"]
    assert all(r["where"].endswith(".py:" + r["where"].rsplit(":", 1)[1]) for r in rows)


def test_guard_allows_loopback(guard, tmp_path):
    guard.install([], str(tmp_path / "e.jsonl"))
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    c = socket.create_connection(srv.getsockname(), timeout=2)
    c.close()
    srv.close()
    assert read_escapes(tmp_path / "e.jsonl") == []


def test_a_live_tool_in_simulation_fails_the_run(guard, tmp_path, monkeypatch):
    """End to end: the mock flag is on, but one tool still calls its live client. The guard
    stops the call, logs it, and `pg sim compare` refuses the run."""
    log = tmp_path / "escapes.jsonl"
    guard.install(["api.deepgram.com"], str(log))

    def live_send_sms(number):  # an unmocked tool: its client opens a socket
        socket.create_connection(("sms-gateway.example", 443), timeout=1)

    with pytest.raises(guard.LiveSystemEscape):
        live_send_sms("98765")
    guard.uninstall()
    result, out = compare(tmp_path, "--escapes", f"leaders={log}")
    assert result.exit_code == 1 and "live system" in result.output
    s = json.loads((out / "sim.json").read_text())
    assert s["escapes"] == 1 and s["safe_for_shadow"] is False
    assert "1 call(s) reached a live system" in (out / "Simulation.html").read_text()


def test_sim_voice_line_filters_the_caller():
    pytest.importorskip("pipecat")
    import asyncio

    from pipecat.frames.frames import TTSAudioRawFrame, TTSStartedFrame, TTSStoppedFrame

    sys.path.insert(0, str(RECIPES))
    try:
        import sim_voice
    finally:
        sys.path.remove(str(RECIPES))

    class Fake:
        async def run_tts(self, text, context_id=None):
            yield TTSStartedFrame()
            for _ in range(5):
                yield TTSAudioRawFrame(_tone(100, 16000, 0.1) , 16000, 1)
            yield TTSStoppedFrame()

    svc = sim_voice.wrap(Fake())

    async def collect():
        return [f async for f in svc.run_tts("hello", "c")]

    frames = asyncio.run(collect())
    kinds = [type(f).__name__ for f in frames]
    assert kinds == ["TTSStartedFrame", "TTSAudioRawFrame", "TTSStoppedFrame"]
    audio = frames[1]
    assert audio.sample_rate == 16000
    assert _rms(audio.audio) < 0.05 * _rms(_tone(100, 16000, 0.5))  # 100 Hz is off the line


def test_recorded_clips_pass_through_the_line_filter(tmp_path):
    from proving_ground.export.audio import read_wav, write_wav

    export = tmp_path / "export"
    shutil.copytree(GOLDEN / "export", export)
    drafts = sc.draft(export, n=10, seed=7)
    first = drafts[0]
    # A 16 kHz recording that is all 100 Hz hum: off the phone line's band.
    write_wav(export / "audio" / f"{first.source_call}.caller.wav", _tone(100, 16000, 10.0),
              16000, "pcm")
    sc.cut_audio(export, [first], tmp_path)
    clip = read_wav(tmp_path / first.recorded_turns[0]["audio"])
    assert clip.sample_rate == 8000
    assert _rms(clip.pcm16) < 0.05 * _rms(_tone(100, 16000, 1.0))
