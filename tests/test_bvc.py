import asyncio
import json
import math
import re
import struct

import pytest
import yaml
from click.testing import CliRunner

from proving_ground import cli
from proving_ground.bvc.dsp import VadParams, estimate_delay_s, frame_rms, vad_starts
from proving_ground.bvc.filters import FilterTiming, GateFilter, run_filter

from .conftest import ROOT

GOLDEN = ROOT / "tests" / "fixtures" / "bvc" / "golden"
MOCK = ROOT / "docs" / "report-mocks" / "BVC.html"


def run_golden(tmp_path, *extra):
    out = tmp_path / "out"
    r = CliRunner().invoke(cli.main, [
        "bvc", "run", str(GOLDEN / "export"), "--refs", str(GOLDEN / "refs" / "refs.jsonl"),
        "--path", str(GOLDEN), "--replay", str(GOLDEN / "replay"), "--speed", "0",
        "--share", "0.4", "--accept-open-setup", "--out", str(out), *extra])
    return r, out


def test_golden_numbers_match_hand_calculation(tmp_path):
    r, out = run_golden(tmp_path)
    assert r.exit_code == 0, r.output
    s = json.loads((out / "bvc.json").read_text())
    exp = yaml.safe_load((GOLDEN.parent / "golden_expected.yaml").read_text())
    assert [p["call_id"] for p in s["noisy_calls"]] == exp["noisy_calls"]
    assert s["compare_stt"] == exp["compare_stt"]
    by = {c["key"]: c for c in s["compared"]}
    for key, fields in exp["compared"].items():
        for f, v in fields.items():
            assert by[key][f] == pytest.approx(v, abs=1e-5), (key, f)
    assert by["krisp"]["added_latency_ms"] < 5  # a gate has no buffering
    rows = {r["vendor"]: r["cells"] for r in s["matrix"]}
    for vendor, cells in exp["matrix"].items():
        for k, v in cells.items():
            assert rows[vendor][k] == (None if v is None else pytest.approx(v, abs=1e-5))
    assert s["scores"]["deepgram|none"]["early_cutoffs"] == exp["deepgram_none_early_cutoffs"]
    assert any("diarization" in n.lower() for n in s["notes"])


def test_report_matches_mock_structure(tmp_path):
    _, out = run_golden(tmp_path)
    html = (out / "BVC.html").read_text()
    mock = MOCK.read_text()
    for needle in ("Stage 3 · Noise and background voice cancellation", "Conclusion",
                   "Filters compared (STT: Finch-Indic)", "Word error rate, noisy calls",
                   "False interruptions per 10 calls", "Early cut-offs", "Added latency, P50",
                   "Runs on", "Each STT candidate, with and without a filter", "No filter",
                   "not available", "Not tested", "Diarization stays off",
                   "no caller turn explains"):
        assert needle in html, needle
        assert needle in mock, f"mock lacks {needle!r}; update the mock in the same change"
    text = re.sub(r"<[^>]+>", " ", html)
    assert not re.search(r"\$\s?\d|\bprice\b|\bcost\b", text, re.I)


def tone(seconds, amp, rate=8000, start=0.0):
    n = int(seconds * rate)
    lead = int(start * rate)
    return struct.pack(f"<{n + lead}h", *([0] * lead + [
        int(amp * math.sin(2 * math.pi * 300 * i / rate)) for i in range(n)]))


def test_energy_vad():
    pcm = tone(0.5, 3000, start=1.0) + b"\0\0" * 8000 + tone(0.1, 3000)
    starts = vad_starts(frame_rms(pcm, 8000), VadParams(start_s=0.2, stop_s=0.4))
    assert starts == [pytest.approx(1.2, abs=0.03)]  # the 0.1 s blip is too short
    assert vad_starts(frame_rms(tone(1.0, 50), 8000)) == []  # under the threshold


def test_gate_filter_and_timing():
    pcm = tone(0.2, 1000) + tone(0.2, 5000)
    timing = FilterTiming()
    out = asyncio.run(run_filter(GateFilter("g", "gate"), pcm, 8000, timing))
    assert len(out) == len(pcm) and out[:3200] == b"\0" * 3200 and out[3200:] == pcm[3200:]
    assert len(timing.frame_ms) == 20 and timing.audio_s == pytest.approx(0.4)


def test_buffering_filter_delay_is_measured():
    class Delay:
        key, label, runs_on, real = "d", "delay", "cpu", True

        async def start(self, rate):
            self.buf = b"\0" * int(0.04 * rate) * 2

        async def filter(self, audio):
            self.buf += audio
            out, self.buf = self.buf[:len(audio)], self.buf[len(audio):]
            return out

        async def stop(self):
            pass

    pcm = tone(0.3, 4000, start=0.2) + b"\0\0" * 4000
    out = asyncio.run(run_filter(Delay(), pcm, 8000, FilterTiming()))
    lag = estimate_delay_s(frame_rms(pcm, 8000, 0.005), frame_rms(out, 8000, 0.005))
    assert lag == pytest.approx(0.04, abs=0.006)


def test_each_filter_feeds_the_right_audio(tmp_path):
    """Standalone filters change what every STT hears; a filter inside an STT gets raw audio."""
    from proving_ground.bvc.run import plan_filters, run_stage3
    from proving_ground.catalog import load_catalog
    from proving_ground.refs.model import load_refs
    from proving_ground.setup.plan import load_plan
    from proving_ground.stt.run import plan_arms

    energy: dict[str, int] = {}

    class Spy:
        real_time = False

        def __init__(self, label, vendor):
            self.label, self.vendor = label, vendor

        def session(self, call_id, rate):
            spy = self

            class S:
                async def start(self, emit):
                    pass

                async def audio(self, chunk, t):
                    energy[spy.label] = energy.get(spy.label, 0) + sum(
                        abs(x) for x in struct.unpack(f"<{len(chunk) // 2}h", chunk))

                async def speech(self, started, t):
                    pass

                async def close(self):
                    pass

            return S()

    plan = load_plan(GOLDEN)
    catalog = load_catalog()
    arms = plan_arms(plan, catalog)
    filters, _ = plan_filters(plan, catalog, arms)
    refs, meta = load_refs(GOLDEN / "refs" / "refs.jsonl")
    run_stage3(GOLDEN / "export", refs, meta, arms, filters,
               lambda arm, key: Spy(f"{arm.vendor}|{key}", arm.vendor), tmp_path,
               share=0.4, speed=0, replay=True)
    assert energy["murf|murf"] == energy["murf|none"] == energy["deepgram|none"]
    assert energy["murf|krisp"] == energy["deepgram|krisp"] < energy["murf|none"]
