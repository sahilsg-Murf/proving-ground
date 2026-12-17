import asyncio
import json
import re
import shutil
import time
from html import unescape

import pytest
import yaml
from click.testing import CliRunner

from proving_ground import cli
from proving_ground.export.schema import Turn
from proving_ground.stt.run import StageError
from proving_ground.tts.judge import (
    PROMPT_VERSION,
    JudgeError,
    ReplayJudge,
    calibrate,
    calibration_ok,
    judge_clip,
    validate,
)
from proving_ground.tts.render import render, resample
from proving_ground.tts.run import run_stage4, turn_tokens
from proving_ground.tts.terms import Item, fixed_items, mine_terms

from .conftest import CANARY, ROOT

GOLDEN = ROOT / "tests" / "fixtures" / "tts" / "golden"
MOCK = ROOT / "docs" / "report-mocks" / "OfflineTTS.html"
EXPECTED = yaml.safe_load((GOLDEN.parent / "golden_expected.yaml").read_text())


def calibrate_golden(tmp_path, judge="google:gemini", gold_judge=None):
    path = tmp_path / "out" / "tts" / "calibration.json"
    r = CliRunner().invoke(cli.main, [
        "tts", "calibrate", "--gold", str(GOLDEN / "gold" / "gold.jsonl"), "--judge", judge,
        "--judge-replay", str(gold_judge or GOLDEN / "gold" / "judge.jsonl"),
        "--out", str(path)])
    assert r.exit_code == 0, r.output
    return path


def run_golden(tmp_path, *extra, judge="google:gemini", calibrated=True, replay=None):
    out = tmp_path / "out"
    if calibrated and not (out / "tts" / "calibration.json").exists():
        calibrate_golden(tmp_path, judge)
    args = ["tts", "run", str(GOLDEN / "export"), "--items", str(GOLDEN / "items.jsonl"),
            "--path", str(GOLDEN), "--judge", judge, "--judge-replay",
            str(GOLDEN / "judge.jsonl"), "--replay", str(replay or GOLDEN / "replay"),
            "--speed", "0", "--out", str(out), *extra]
    return CliRunner().invoke(cli.main, args), out


def test_golden_numbers_match_hand_calculation(tmp_path):
    result, out = run_golden(tmp_path, "--accept-open-setup")
    assert result.exit_code == 0, result.output
    s = json.loads((out / "tts.json").read_text())
    cal = s["judge"]["calibration"]
    for k, v in EXPECTED["calibration"].items():
        assert cal[k] == pytest.approx(v), k
    assert s["judge"]["counts_shown"] is True
    assert s["judge"]["agreement"] == pytest.approx(EXPECTED["agreement"], abs=1e-5)
    assert s["items"] == {"terms": 7, "fixed": 15, "turns": 5, "latency_turns": 5}
    by = {v["label"]: v for v in s["vendors"]}
    for label in ("Murf Falcon", "Cartesia Sonic-2 (incumbent)", "ElevenLabs Flash v2.5"):
        exp, v = EXPECTED[label], by[label]
        for k in ("judged", "vendor_errors", "client_hangups", "close_codes", "judge_invalid"):
            assert v[k] == exp[k], (label, k)
        for k in ("errors_per_100_terms", "number_date_reading", "skipped_per_100_turns",
                  "stop_after_interrupt_ms"):
            assert v[k] == pytest.approx(exp[k], abs=1e-5), (label, k)
        for p, ms in exp["first_audio"].items():
            assert v["first_audio_ms"][p] == pytest.approx(ms), (label, p)
        assert v["token_pace"] == "logged"
    assert by["Cartesia Sonic-2 (incumbent)"]["role"] == "incumbent"
    assert len(s["errors_found"]) == EXPECTED["errors_found"]
    html = (out / "OfflineTTS.html").read_text()
    for x in s["errors_found"]:
        assert (out / x["clip"]).exists()
        assert f'data-src="{x["clip"]}"' in html
    assert "tie for the fewest TTS errors" in html


def test_clips_are_at_line_rate_and_encoding(tmp_path):
    from proving_ground.export.audio import read_wav

    _, out = run_golden(tmp_path, "--accept-open-setup")
    a = read_wav(out / "tts" / "audio" / "murf-falcon" / "t-0001.wav")
    assert (a.sample_rate, a.source_encoding) == (8000, "mulaw")
    _, out2 = run_golden(tmp_path / "pcm", "--accept-open-setup", "--line", "pcm/16000")
    a = read_wav(out2 / "tts" / "audio" / "murf-falcon" / "t-0001.wav")
    assert (a.sample_rate, a.source_encoding) == (16000, "pcm")


def test_report_matches_mock_structure(tmp_path):
    _, out = run_golden(tmp_path, "--accept-open-setup")
    html = unescape((out / "OfflineTTS.html").read_text())
    mock = unescape(MOCK.read_text())
    for needle in ("Stage 4 · Offline TTS: errors, numbers and latency on your own text",
                   "Conclusion", "How TTS errors are caught", "Mine terms.", "Render.",
                   "Judge.", "Count.", "Judge check",
                   "Precision on Murf's Hindi and code-mixed gold set", "Recall on the same set",
                   "Same verdict on all 3 repeats", "a model from no vendor under test",
                   "8 kHz µ-law", "Results by vendor", "TTS errors per 100 terms",
                   "Number and date reading", "Skipped or added words per 100 turns",
                   "First audio P10 / P50 / P90 / P99 ms", "Stop after interrupt P50 ms",
                   "LLM tokens replayed at their logged pace", "Errors and load",
                   "Vendor errors", "Client hang-ups", "Close codes", "Parallel streams",
                   "First audio under load P50 / P90 ms", "Errors found", "Text sent",
                   "Error type", "Judge's note", 'class="play"'):
        assert needle in html, needle
        assert needle in mock, f"mock lacks {needle!r}; update the mock in the same change"
    assert "Sample data" in html


def test_report_has_no_prices(tmp_path):
    _, out = run_golden(tmp_path, "--accept-open-setup")
    text = re.sub(r"<[^>]+>", " ", (out / "OfflineTTS.html").read_text())
    assert not re.search(r"\$\s?\d|\bprice\b|\bcost\b|per minute|per character|per hour",
                         text, re.I)


def test_uncalibrated_judge_withholds_counts(tmp_path):
    result, out = run_golden(tmp_path, "--accept-open-setup", calibrated=False)
    assert result.exit_code == 0, result.output
    assert "withheld" in result.output
    s = json.loads((out / "tts.json").read_text())
    assert s["judge"]["counts_shown"] is False
    assert s["errors_found"] == []
    for v in s["vendors"]:
        assert v["errors_per_100_terms"] is None and v["number_date_reading"] is None
        assert v["first_audio_ms"]["p50"] is not None  # timing does not need the judge
    html = (out / "OfflineTTS.html").read_text()
    assert "Error counts are withheld" in html


def test_judge_below_gate_or_for_another_model_withholds_counts(tmp_path):
    weak = tmp_path / "weak.jsonl"  # catches only 2 of 5 errors
    rows = [json.loads(x) for x in (GOLDEN / "gold" / "judge.jsonl").read_text().splitlines()]
    weak.write_text("".join(json.dumps(r) + "\n" for r in rows[:2]))
    calibrate_golden(tmp_path, gold_judge=weak)
    result, out = run_golden(tmp_path, "--accept-open-setup")
    s = json.loads((out / "tts.json").read_text())
    assert s["judge"]["counts_shown"] is False
    assert "below the gate" in s["judge"]["withheld_because"]
    ok, why = calibration_ok({"judge": "google:gemini", "prompt_version": PROMPT_VERSION,
                              "precision": 0.9, "recall": 0.9}, "openai:gpt-audio")
    assert not ok and "another judge" in why


def test_judge_from_a_vendor_under_test_is_refused(tmp_path):
    result, _ = run_golden(tmp_path, "--accept-open-setup", judge="elevenlabs:scribe")
    assert result.exit_code == 1 and "under test" in result.output


def test_open_setup_failures_block_the_stage(tmp_path):
    setup = tmp_path / "setup.json"
    setup.write_text(json.dumps({"results": [
        {"check": "tts.streaming", "service": "tts:cartesia:plan:2", "status": "fail",
         "note": "REST endpoint"},
        {"check": "stt.streaming", "service": "stt:cartesia:plan:2", "status": "fail"}]}))
    result, _ = run_golden(tmp_path, "--setup", str(setup))
    assert result.exit_code == 1 and "tts.streaming" in result.output
    assert "stt.streaming" not in result.output


def test_client_hangup_is_not_a_vendor_error(tmp_path):
    result, out = run_golden(tmp_path, "--accept-open-setup")
    by = {v["vendor"]: v for v in json.loads((out / "tts.json").read_text())["vendors"]}
    assert by["murf"]["client_hangups"] == 1 and by["murf"]["vendor_errors"] == 0


def test_validate_checks_every_field():
    good = {"error": True, "type": "glitch", "words": ["a"], "note": "cut"}
    assert validate(good) == good
    for bad in ("yes", {"error": "yes", "type": None, "words": [], "note": ""},
                {**good, "type": "accent"}, {**good, "extra": 1}, {**good, "words": "a"},
                {**good, "note": "x" * 301}, {k: v for k, v in good.items() if k != "note"},
                {"error": True, "type": None, "words": [], "note": ""}):
        with pytest.raises(JudgeError):
            validate(bad)


def test_judge_retries_invalid_then_votes(tmp_path):
    rows = tmp_path / "j.jsonl"
    rows.write_text(json.dumps({"key": "k", "responses": [
        "not json", {"error": True, "type": "glitch", "words": [], "note": "cut"},
        {"error": False, "type": None, "words": [], "note": ""},
        {"error": True, "type": "glitch", "words": [], "note": "cut"}]}) + "\n")
    v = judge_clip(ReplayJudge(rows), tmp_path / "x.wav", "t", "k", repeats=3)
    assert v.error is True and v.agree is False and v.invalid == 1
    rows.write_text(json.dumps({"key": "k", "responses": [
        {"error": False, "type": None, "words": [], "note": ""},
        {"error": True, "type": "glitch", "words": [], "note": "cut"},
        {"error": False, "type": None, "words": [], "note": ""}]}) + "\n")
    v = judge_clip(ReplayJudge(rows), tmp_path / "x.wav", "t", "k", repeats=3)
    assert v.error is False and v.agree is False  # one dissent does not flag the clip
    rows.write_text(json.dumps({"key": "k", "responses": ["junk"]}) + "\n")
    v = judge_clip(ReplayJudge(rows), tmp_path / "x.wav", "t", "k", repeats=1)
    assert v.error is None and v.invalid == 3  # first try plus 2 retries


def test_calibration_reproduces_precision_and_recall():
    gold = [json.loads(x) for x in (GOLDEN / "gold" / "gold.jsonl").read_text().splitlines()]
    cal = calibrate(ReplayJudge(GOLDEN / "gold" / "judge.jsonl", "google:gemini"), gold,
                    GOLDEN / "gold")
    assert (cal["precision"], cal["recall"]) == (0.8, 0.8)
    assert calibration_ok(cal, "google:gemini") == (True, "")


def test_turn_tokens_use_logged_pace_else_estimate():
    t = Turn("c", 1, "agent", 0.0, 1.0, 2.0, "a b c",
             extra={"llm_tokens": [[10.0, "a "], [10.25, "b "], [10.4, "c"]]})
    assert turn_tokens(t) == ([(0.0, "a "), (0.25, "b "), (0.4, "c")], True)
    t = Turn("c", 1, "agent", 0.0, 1.0, 2.0, "a b")
    toks, logged = turn_tokens(t)
    assert not logged and [x for _, x in toks] == ["a ", "b"]


class _RealTimeTTS:
    """A fake streaming TTS on the wall clock: speaks 120 ms after the first full stop."""
    real_time = True
    label = vendor = "fake"

    def session(self, rate):
        outer = self

        class S:
            async def start(self, emit):
                self.emit, self.task, self.loop = emit, None, asyncio.get_running_loop()

            async def text(self, tok, t):
                if "." in tok and self.task is None:
                    self.task = asyncio.create_task(self.speak())

            async def speak(self):
                await asyncio.sleep(0.12)
                for _ in range(50):
                    self.emit("audio", b"\0\0" * 160, rate)
                    await asyncio.sleep(0.02)

            async def end(self, t):
                pass

            def first_audio_t(self):
                return 0.0

            async def interrupt(self, t):
                if self.task:
                    self.task.cancel()

            async def close(self):
                if self.task:
                    with __import__("contextlib").suppress(asyncio.CancelledError):
                        await self.task
        outer.s = S()
        return outer.s


def test_latency_is_timed_from_first_token_at_logged_pace():
    # Sentence ends at 0.3 s; TTS answers 120 ms later: first audio ≈ 420 ms after token 1.
    tokens = [(0.0, "Your "), (0.15, "EMI "), (0.3, "is due.")]
    start = time.monotonic()
    r = asyncio.run(render(_RealTimeTTS(), tokens, 8000, speed=1.0, interrupt_after_s=0.2))
    assert 390 <= r.first_audio_ms <= 520, r.first_audio_ms
    assert r.stop_ms is not None and r.stop_ms <= 60
    assert time.monotonic() - start < 3


def test_judge_exclusion_in_run_stage4(tmp_path):
    class A:
        vendor, label, real_time = "google", "Google Chirp", False
    with pytest.raises(StageError, match="under test"):
        run_stage4([], [], [A()], ReplayJudge(GOLDEN / "judge.jsonl", "google:gemini"),
                   tmp_path)


def test_mining_finds_each_category_and_fixed_sets():
    items = mine_terms(["आपकी EMI ₹1,25,000 है, 5 March tak.", "Namaste Ravindranath ji.",
                        "Call 98765 43210 for your 3rd payment of Rs 500.",
                        "आपका payment pending है।"])
    cats = {i.term: i.category for i in items}
    assert cats["EMI"] == "acronym" and cats["₹1,25,000"] == "amount"
    assert cats["5 March"] == "date" and cats["Ravindranath"] == "name"
    assert cats["98765 43210"] == "number" and cats["3rd"] == "ordinal"
    assert cats["payment"] == "code_mixed" and cats["Rs 500"] == "amount"
    assert all(isinstance(i, Item) and i.term in i.text for i in items)
    assert len(fixed_items(["devanagari", "latin"])) == 9 + 9 + 6


def test_resample_halves_length():
    pcm = b"\x01\x00" * 160
    assert len(resample(pcm, 16000, 8000)) == 160


def test_mine_cli_writes_items(tmp_path):
    out = tmp_path / "items.jsonl"
    r = CliRunner().invoke(cli.main, ["tts", "mine", str(GOLDEN / "export"), "--scripts",
                                      "devanagari", "--out", str(out)])
    assert r.exit_code == 0, r.output
    assert out.read_text() == (GOLDEN / "items.jsonl").read_text()


def test_no_key_in_tts_errors(tmp_path):
    from proving_ground.redact import Secret

    Secret(CANARY)  # a resolved key registers itself with the scrubber
    replay = tmp_path / "replay"
    shutil.copytree(GOLDEN / "replay", replay)
    s = json.loads((replay / "cartesia.json").read_text())
    s["errors"] = {"This is your 21st payment.": {"error": f"401 bad key {CANARY}",
                                                   "code": 4001}}
    (replay / "cartesia.json").write_text(json.dumps(s))
    result, out = run_golden(tmp_path, "--accept-open-setup", replay=replay)
    assert result.exit_code == 0, result.output
    verdicts = json.loads((out / "tts" / "cartesia-sonic-2-incumbent.verdicts.json").read_text())
    assert any(r["error"] and "401" in r["error"] for r in verdicts)
    for p in out.rglob("*"):
        if p.is_file() and p.suffix in (".json", ".html"):
            assert CANARY not in p.read_text(), p
    assert CANARY not in result.output


def test_pipecat_tts_adapter_with_a_fake_service():
    pytest.importorskip("pipecat")
    from pipecat.frames.frames import TTSAudioRawFrame
    from pipecat.services.tts_service import TTSService

    from proving_ground.tts.adapters.pipecat import PipecatTTSAdapter

    spoken = []

    class FakeTTS(TTSService):
        def __init__(self, **kw):
            super().__init__(**kw)

        def can_generate_metrics(self):
            return False

        async def run_tts(self, text, context_id=None):
            spoken.append(text)
            await asyncio.sleep(0.1)
            for _ in range(40):
                yield TTSAudioRawFrame(b"\1\0" * 160, self.sample_rate, 1)
                await asyncio.sleep(0.02)

    adapter = PipecatTTSAdapter(FakeTTS, {}, "fake", "fake", idle_s=0.3, max_s=5)
    tokens = [(0.0, "Your "), (0.1, "EMI "), (0.2, "is due. "), (0.3, "Thank "), (0.4, "you.")]
    r = asyncio.run(render(adapter, tokens, 8000, speed=1.0))
    assert r.error is None, r.error
    assert r.first_audio_ms is not None and 200 <= r.first_audio_ms <= 800
    assert "".join(spoken).replace(" ", "") == "YourEMIisdue.Thankyou."
    stopped = asyncio.run(render(adapter, tokens, 8000, speed=1.0, interrupt_after_s=0.2))
    assert len(stopped.frames) < len(r.frames)
