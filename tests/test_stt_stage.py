import asyncio
import json
import re
import shutil

import pytest
import yaml
from click.testing import CliRunner

from proving_ground import cli
from proving_ground.export.schema import Turn
from proving_ground.stt.adapters.pipecat import build_kwargs
from proving_ground.stt.runner import Final, assign_finals, classify_error, stream_call

from .conftest import CANARY, ROOT

GOLDEN = ROOT / "tests" / "fixtures" / "stt" / "golden"
MOCK = ROOT / "docs" / "report-mocks" / "OfflineSTT.html"
T0 = 1_765_000_000.0


def run_golden(tmp_path, *extra, refs=None, replay=None):
    out = tmp_path / "out"
    args = ["stt", "run", str(GOLDEN / "export"), "--refs",
            str(refs or GOLDEN / "refs" / "refs.jsonl"), "--path", str(GOLDEN),
            "--replay", str(replay or GOLDEN / "replay"), "--speed", "0", "--out", str(out),
            *extra]
    return CliRunner().invoke(cli.main, args), out


def test_golden_numbers_match_hand_calculation(tmp_path):
    result, out = run_golden(tmp_path, "--accept-open-setup")
    assert result.exit_code == 0, result.output
    summary = json.loads((out / "stt.json").read_text())
    expected = yaml.safe_load((GOLDEN.parent / "golden_expected.yaml").read_text())
    by = {v["label"]: v for v in summary["vendors"]}
    for label, exp in expected.items():
        if label == "largest_errors":
            continue
        v = by[label]
        for key in ("wer", "entities", "short_replies", "script_match", "early_cutoffs",
                    "missing_finals"):
            assert v[key] == pytest.approx(exp[key], abs=1e-5), (label, key)
        assert v["vendor_errors"] == exp["vendor_errors"]
        assert v["client_hangups"] == 0
        assert v["time_to_final_ms"]["p50"] == pytest.approx(exp["p50"])
        assert v["time_to_final_ms"]["p90"] == pytest.approx(exp["p90"])
        for b, w in exp["buckets"].items():
            assert v["wer_by_bucket"][b]["wer"] == pytest.approx(w), (label, b)
    assert [x["utterance_id"] for x in summary["largest_errors"]] == expected["largest_errors"]
    assert by["Deepgram Nova-3 (incumbent)"]["role"] == "incumbent"
    # Clips for the Play buttons exist, and the report links them.
    html = (out / "OfflineSTT.html").read_text()
    for x in summary["largest_errors"]:
        assert (out / x["clip"]).exists()
        assert f'data-src="{x["clip"]}"' in html


def test_report_matches_mock_structure(tmp_path):
    result, out = run_golden(tmp_path, "--accept-open-setup")
    html = (out / "OfflineSTT.html").read_text()
    mock = MOCK.read_text()
    for needle in ("Stage 2 · Offline STT: accuracy on your own caller audio", "Conclusion",
                   "How references are built", "Kept as written", "Fixed by judge",
                   "Masked (unclear words)", "Dropped", "Synthetic, known text",
                   "Results by vendor", "Word error rate", "Entities", "Short replies",
                   "Script match", "Time to final P50 / P90 / P99 ms", "Early cut-offs",
                   "Word error rate by language", "Hindi (Devanagari)", "English (India)",
                   "Code-mixed", "Errors and timing", "Vendor errors", "Client hang-ups",
                   "No final", "Final after 2 s", "Largest errors", "Call · time",
                   "Caller said", "Reference", 'class="play"', "oracle VAD"):
        assert needle in html, needle
        assert needle in mock, f"mock lacks {needle!r}; update the mock in the same change"
    for rule in (".t{width:100%", ".play{border:1px solid"):
        assert rule in html and rule in mock
    assert "Sample data" in html  # replay runs are marked


def test_report_has_no_prices_and_masks_ids(tmp_path):
    _, out = run_golden(tmp_path, "--accept-open-setup")
    text = re.sub(r"<[^>]+>", " ", (out / "OfflineSTT.html").read_text())
    # Amounts the caller said are data; vendor prices and costs never appear.
    assert not re.search(r"\$\s?\d|\bprice\b|\bcost\b|per minute|per hour", text, re.I)
    assert "9876543210" not in text and "98765 43210" not in text


def test_open_setup_failures_block_the_stage(tmp_path):
    setup = tmp_path / "setup.json"
    setup.write_text(json.dumps({"results": [
        {"check": "stt.streaming", "service": "stt:sarvam:plan:2", "status": "fail",
         "note": "batch endpoint"}]}))
    result, _ = run_golden(tmp_path, "--setup", str(setup))
    assert result.exit_code == 1
    assert "stt.streaming" in result.output and "--accept-open-setup" in result.output
    result, _ = run_golden(tmp_path)  # no setup.json at all
    assert result.exit_code == 1 and "pg setup check" in result.output


def test_only_planned_vendors_run(tmp_path):
    result, _ = run_golden(tmp_path, "--accept-open-setup", "--only", "elevenlabs")
    assert result.exit_code == 1 and "only planned vendors are tested" in result.output


def test_references_built_by_a_tested_vendor_are_refused(tmp_path):
    refs = tmp_path / "refs"
    shutil.copytree(GOLDEN / "refs", refs)
    meta = json.loads((refs / "refs.meta.json").read_text())
    meta["teachers"].append("sarvam:saarika")
    (refs / "refs.meta.json").write_text(json.dumps(meta))
    result, _ = run_golden(tmp_path, "--accept-open-setup", refs=refs / "refs.jsonl")
    assert result.exit_code == 1 and "sarvam" in result.output and "rebuild" in result.output


def test_client_hangup_is_not_a_vendor_error(tmp_path):
    replay = tmp_path / "replay"
    shutil.copytree(GOLDEN / "replay", replay)
    with (replay / "sarvam.jsonl").open("a") as fh:
        fh.write(json.dumps({"call_id": "c-1002", "at": 9.6, "error": "broken pipe",
                             "kind": "client_hangup"}) + "\n")
    result, out = run_golden(tmp_path, "--accept-open-setup", replay=replay)
    assert result.exit_code == 0, result.output
    by = {v["label"]: v for v in json.loads((out / "stt.json").read_text())["vendors"]}
    assert by["Sarvam Saaras v3"]["client_hangups"] == 1
    assert by["Sarvam Saaras v3"]["vendor_errors"] == 0


def test_classify_error():
    assert classify_error(BrokenPipeError())[0] == "client_hangup"
    exc = RuntimeError("x")
    exc.code = 499
    assert classify_error(exc) == ("client_hangup", 499)
    exc.code = 1011
    assert classify_error(exc) == ("vendor", 1011)


def _turn(i, start, end):
    return Turn("c", i, "caller", T0, T0 + start, T0 + end)


def test_assign_finals():
    turns = [_turn(0, 1.0, 3.0), _turn(2, 6.0, 8.0)]
    finals = [Final(0.2, "noise"), Final(2.0, "early"), Final(3.4, "rest"),
              Final(6.1, "late for first?")]
    hyps, unassigned = assign_finals(turns, finals)
    assert unassigned == 1
    assert hyps[0].text == "early rest" and hyps[0].early_cut
    assert hyps[0].latency_ms == pytest.approx(400)
    # 6.1 s falls in the second utterance; the first already had a covering final.
    assert hyps[1].text == "late for first?" and hyps[1].latency_ms is None
    hyps, _ = assign_finals(turns, [Final(6.1, "late")])
    assert hyps[0].text == "late" and hyps[0].latency_ms == pytest.approx(3100)
    assert hyps[0].late and hyps[1].missing


class _EchoAdapter:
    """Says 'ok' when told speech stopped; times come from the runner's clock."""

    label, vendor, real_time = "echo", "echo", True

    def session(self, call_id, sample_rate):
        adapter = self

        class S:
            async def start(self, emit):
                self.emit = emit

            async def audio(self, chunk, t):
                adapter.chunks = getattr(adapter, "chunks", 0) + 1

            async def speech(self, started, t):
                if not started:
                    self.emit("final", "ok")

            async def close(self):
                pass

        return S()


def test_stream_call_paces_audio_and_marks_speech():
    adapter = _EchoAdapter()
    pcm = b"\0\0" * 8000  # one second at 8 kHz
    run = asyncio.run(stream_call(adapter, "c", pcm, 8000, [_turn(0, 0.2, 0.6)], speed=10.0,
                                  tail_s=0.2))
    assert adapter.chunks == 60  # 50 audio chunks + 10 of tail silence
    assert len(run.finals) == 1 and run.finals[0].t == pytest.approx(0.6, abs=0.1)
    run = asyncio.run(stream_call(adapter, "c", pcm, 8000, [_turn(0, 0.2, 0.6)], vad="none"))
    assert run.finals == []


def test_build_kwargs_nests_dotted_args():
    class Service:
        class InputParams:
            def __init__(self, **kw):
                self.kw = kw

    kwargs = build_kwargs({"params.model": "finch-indic", "params.language": ["hi", "en"],
                           "sample_rate": 8000}, {"params": ".InputParams"}, Service)
    assert kwargs["sample_rate"] == 8000
    assert kwargs["params"].kw == {"model": "finch-indic", "language": ["hi", "en"]}
    with pytest.raises(ValueError, match="nested_classes"):
        build_kwargs({"live_options.model": "x"}, {}, Service)


def test_pipecat_adapter_with_a_fake_service():
    pytest.importorskip("pipecat")
    from pipecat.frames.frames import TranscriptionFrame, VADUserStoppedSpeakingFrame
    from pipecat.services.stt_service import STTService

    from proving_ground.stt.adapters.pipecat import PipecatAdapter

    class FakeSTT(STTService):
        async def run_stt(self, audio):
            yield None

        async def process_frame(self, frame, direction):
            await super().process_frame(frame, direction)
            if isinstance(frame, VADUserStoppedSpeakingFrame):
                await self.push_frame(TranscriptionFrame("haan ji", "u", "t"))

    adapter = PipecatAdapter(FakeSTT, {}, "fake", "fake")
    run = asyncio.run(stream_call(adapter, "c", b"\1\0" * 16000, 8000, [_turn(0, 0.5, 1.2)],
                                  speed=4.0, tail_s=0.5))
    assert [f.text for f in run.finals] == ["haan ji"] and run.error is None


def test_vendor_error_text_never_keeps_a_key():
    from proving_ground.redact import Secret

    Secret(CANARY)  # a resolved key registers itself with the scrubber

    class Leaky(_EchoAdapter):
        def session(self, call_id, sample_rate):
            s = super().session(call_id, sample_rate)

            async def audio(chunk, t):
                raise ConnectionError(f"403 for wss://x/listen?api_key={CANARY}")

            s.audio = audio
            return s

    run = asyncio.run(stream_call(Leaky(), "c", b"\0\0" * 800, 8000, [], speed=0))
    assert run.error_kind == "vendor"
    assert CANARY not in json.dumps(run.to_json())


def test_keyword_boosting_and_load(tmp_path):
    result, out = run_golden(tmp_path, "--accept-open-setup", "--hints-ab", "--load-streams",
                             "12")
    assert result.exit_code == 0, result.output
    s = json.loads((out / "stt.json").read_text())
    # Only Murf carries hints in the plan; without them it mishears "EMI" once.
    assert [b["label"] for b in s["keyword_boosting"]] == ["Murf Finch-Indic"]
    b = s["keyword_boosting"][0]
    assert b["with"] == 1.0 and b["without"] == pytest.approx(2 / 3)
    # S8: the longest call (c-1001) streamed 12 times at once per vendor.
    load = {x["label"]: x for x in s["load"]}
    assert all(x["streams"] == 12 and x["vendor_errors"] == 0 for x in load.values())
    assert load["Murf Finch-Indic"]["p50"] == pytest.approx(200)
    html = (out / "OfflineSTT.html").read_text()
    mock = MOCK.read_text()
    for needle in ("Keyword boosting", "Entities, with hints", "Entities, without hints",
                   "Load at peak concurrency", "Parallel streams", "Close codes"):
        assert needle in html and needle in mock, needle
