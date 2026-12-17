"""Stages 6 and 7: shadow tee, routing hook, scorecards, gates and the live views."""

import asyncio
import importlib.util
import json
import re
import time
from html import unescape

import pytest
import yaml
from click.testing import CliRunner

from proving_ground import cli
from proving_ground.live.gates import canary_summary, latency_summary, shadow_summary
from proving_ground.live.records import RecordError, load_scorecards, load_shadow
from proving_ground.stt.metrics import percentile

from .conftest import ROOT

G = ROOT / "tests/fixtures/live/golden"
EXP = yaml.safe_load((ROOT / "tests/fixtures/live/golden_expected.yaml").read_text())
MOCKS = ROOT / "docs/report-mocks"
RECIPES = ROOT / "skill/recipes/pipecat"


def _load(name):
    spec = importlib.util.spec_from_file_location(f"pg_{name}", RECIPES / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


shadow_tts = _load("shadow_tts")
routing = _load("routing_hook")
scorecard = _load("scorecard")


def _text(html):
    return unescape(re.sub(r"<[^>]+>", " ", html))


def _run(*args):
    return CliRunner().invoke(cli.main, [str(a) for a in args])


@pytest.fixture
def cards():
    return load_scorecards(G / "scorecards.jsonl")


# --- golden numbers ------------------------------------------------------------------------

def test_fixture_rebuilds_byte_identical(tmp_path, monkeypatch):
    mod = importlib.util.spec_from_file_location("mg", ROOT / "tests/fixtures/live/make_golden.py")
    mg = importlib.util.module_from_spec(mod)
    mod.loader.exec_module(mg)
    monkeypatch.setattr(mg, "HERE", tmp_path / "golden")
    mg.main()
    for f in G.iterdir():
        assert (tmp_path / "golden" / f.name).read_bytes() == f.read_bytes(), f.name


def test_shadow_golden(cards):
    e = EXP["shadow"]
    live = [c for c in cards if c["stage"] == "shadow"]
    s = shadow_summary(load_shadow(G / "shadow.jsonl"), live, {"shadow_min_turns": 50})
    for k in ("sampled", "live_turns", "peak_inflight", "limit_closes", "live_effect_ms"):
        assert s[k] == e[k], k
    assert s["share"] == pytest.approx(e["share"])
    assert s["hours"] == pytest.approx(e["hours"])
    rows = {r["gate"].split(",")[0]: r for r in s["rows"]}
    tts = rows["TTS vendor errors"]
    assert (tts["a"], tts["b"], tts["result"]) == (e["tts_live"], e["tts_shadow"], "Pass")
    assert rows["STT vendor errors"]["result"] == "Not shadowed"
    hang = rows["Client hang-ups (499"]
    assert hang["a"] == pytest.approx(e["hangups_live"])
    assert hang["b"] == pytest.approx(e["hangups_shadow"], abs=1e-4)
    assert s["open_canary"] is e["open_with_plan"]
    assert shadow_summary(load_shadow(G / "shadow.jsonl"), live)["open_canary"] is \
        e["open_with_defaults"]


def test_canary_golden(cards):
    e = EXP["canary"]
    s = canary_summary(cards, "pg_tts", "elevenlabs", "murf", outcome="promise_to_pay")
    assert (s["canary_calls"], s["control_calls"]) == (e["canary_calls"], e["control_calls"])
    got = {r["measure"]: r for r in s["rows"]}
    for name, key in (("Voice-to-voice latency, P90", "v2v_p90"),
                      ("Call completion", "completion"),
                      ("Early hang-ups (first 10 s)", "early_hangups"),
                      ("Vendor errors, excluding hang-ups", "vendor_errors"),
                      ("Repeats (“sorry?”) per call", "repeats"),
                      ("Promise-to-pay rate", "outcome")):
        assert [got[name]["a"], got[name]["b"]] == pytest.approx(e[key], abs=1e-5), name
    assert got["Promise-to-pay rate"]["result"] == e["outcome_result"]
    assert not s["failed"]
    assert [[x["stage"], x["canary"], x["control"], x["gates"]] for x in s["stages"]] == \
        e["stages"]
    assert s["stage_ready"] is e["stage_ready"]
    assert s["versions"] == ["collections-v42"]


def test_latency_golden(cards):
    e = EXP["latency"]
    s = latency_summary([c for c in cards if c["stage"].startswith("canary")])
    by = {x["key"]: x for x in s["stacks"]}
    comp = lambda st, f: next(c for c in st["components"] if c["field"] == f)  # noqa: E731
    inc, lead = by["elevenlabs+deepgram"], by["murf+deepgram"]
    assert comp(inc, "v2v_ms")["p50"] == e["incumbents"]["v2v_p50"]
    assert comp(inc, "tts_first_audio_ms")["p50"] == e["incumbents"]["tts_p50"]
    assert not any(c["field"] == "bvc_ms" for c in inc["components"])
    assert comp(lead, "bvc_ms")["p50"] == e["leaders"]["bvc_p50"]
    assert comp(lead, "v2v_ms")["p50"] == e["leaders"]["v2v_p50"]
    assert inc["errors"]["tts"] == pytest.approx(e["incumbents"]["tts_errors"], abs=1e-5)
    assert lead["errors"]["tts"] == pytest.approx(e["leaders"]["tts_errors"], abs=1e-5)


def test_v2v_is_measured_not_summed():
    card = scorecard.Scorecard("x", "canary-5", started_at=1000.0)
    card.turn(start=1000.0, caller_end=1001.0, stt_final=1001.2, llm_first_token=1001.5,
              tts_first_audio=1001.6, endpoint_ms=300, transport_ms=50)
    t = card.record(ended_at=1010.0)["turn_timings"][0]
    assert t["v2v_ms"] == 600  # caller's last word to first audio, endpoint not added


# --- client hang-ups never count as vendor errors -------------------------------------------

@pytest.mark.parametrize("exc", [BrokenPipeError(), ConnectionResetError(), 499])
def test_scorecard_hangup_is_not_a_vendor_error(exc):
    card = scorecard.Scorecard("x", "canary-5", started_at=1.0)
    card.error("tts", exc)
    rec = card.record(ended_at=2.0)
    assert rec["client_hangup"] is True
    assert rec["vendor_errors"] == {"stt": 0, "llm": 0, "tts": 0}
    assert rec["failed_turns"] == 0


def test_scorecard_vendor_error_and_limit_close():
    class Close(Exception):
        code = 4029

    card = scorecard.Scorecard("x", "canary-5", started_at=1.0)
    card.error("tts", Close())
    card.error("stt", RuntimeError("5xx"), fallback=True)
    rec = card.record(ended_at=2.0)
    assert rec["vendor_errors"] == {"stt": 1, "llm": 0, "tts": 1}
    assert rec["close_codes"] == [4029]
    assert (rec["failed_turns"], rec["fallbacks"], rec["client_hangup"]) == (1, 1, False)


def test_shadow_hangup_is_not_a_vendor_error(tmp_path):
    async def synth(text):
        raise BrokenPipeError

    rows = asyncio.run(_drain(synth, tmp_path, n=5))
    assert {r["error_kind"] for r in rows} == {"client_hangup"}
    s = shadow_summary(rows, [], {"shadow_min_turns": 1})
    tts = next(r for r in s["rows"] if r["gate"].startswith("TTS"))
    assert tts["b"] == 0.0


def test_hangups_in_gates_do_not_fail_the_canary(cards):
    bumped = json.loads(json.dumps([{k: v for k, v in c.items()} for c in cards]))
    for c in bumped:
        if c["route"].get("vendor") == "murf":
            c["client_hangup"] = True
            c["duration_s"] = 30.0
    s = canary_summary(bumped, "pg_tts", "elevenlabs", "murf")
    assert not s["failed"]


# --- shadow tee ------------------------------------------------------------------------------

async def _drain(synth, tmp_path, n=5, **kw):
    log = tmp_path / "shadow.jsonl"
    log.unlink(missing_ok=True)
    tee = shadow_tts.ShadowTee(synth, "cand", share=1.0, log_path=str(log), **kw)
    await tee.start()
    for i in range(n):
        tee.offer("call", i, "hello there")
    for _ in range(200):
        if tee.counts["done"] >= tee.counts["queued"]:
            break
        await asyncio.sleep(0.01)
    await tee.stop()
    return [json.loads(x) for x in log.read_text().splitlines()] if log.exists() else []


def test_offer_is_plain_and_never_blocks():
    import inspect

    assert not inspect.iscoroutinefunction(shadow_tts.ShadowTee.offer)

    async def go():
        async def never(text):
            await asyncio.sleep(3600)

        tee = shadow_tts.ShadowTee(never, "cand", share=1.0, queue_size=4, streams=1)
        t0 = time.perf_counter()
        results = [tee.offer("c", i, "hi") for i in range(50)]
        took = time.perf_counter() - t0
        return tee, results, took

    tee, results, took = asyncio.run(go())
    assert took < 0.05
    assert results.count(True) == 4  # the queue is bounded
    assert tee.counts["dropped"] == 46


def test_streams_are_bounded(tmp_path):
    peak = {"now": 0, "max": 0}

    async def synth(text):
        peak["now"] += 1
        peak["max"] = max(peak["max"], peak["now"])
        await asyncio.sleep(0.02)
        peak["now"] -= 1
        return {"first_audio_ms": 20.0, "audio_bytes": 100}

    rows = asyncio.run(_drain(synth, tmp_path, n=20, streams=3, queue_size=64))
    assert len(rows) == 20
    assert peak["max"] == 3
    assert max(r["inflight"] for r in rows) == 3


def test_offer_swallows_faults():
    tee = shadow_tts.ShadowTee(None, "cand", share=1.0)
    tee.sampled = lambda *a: 1 / 0
    assert tee.offer("c", 1, "hi") is False


@pytest.mark.parametrize("code", [429, 1008, 4029])
def test_limit_close_backs_off(tmp_path, code):
    clock = {"t": 100.0}

    class Limit(Exception):
        pass

    async def synth(text):
        e = Limit()
        e.status = code
        raise e

    async def go():
        tee = shadow_tts.ShadowTee(synth, "cand", share=1.0, streams=1, backoff_s=2.0,
                                   log_path=str(tmp_path / "s.jsonl"),
                                   clock=lambda: clock["t"])
        await tee.start()
        assert tee.offer("c", 1, "hi")
        while tee.counts["done"] < 1:
            await asyncio.sleep(0.005)
        assert tee.paused_until == 102.0
        assert tee.offer("c", 2, "hi") is False and tee.counts["paused"] == 1
        clock["t"] = 102.5
        assert tee.offer("c", 3, "hi")
        while tee.counts["done"] < 2:
            await asyncio.sleep(0.005)
        assert tee.paused_until == 102.5 + 4.0  # the delay doubles
        await tee.stop()

    asyncio.run(go())
    rows = [json.loads(x) for x in (tmp_path / "s.jsonl").read_text().splitlines()]
    assert [r["close_code"] for r in rows] == [code, code]
    assert [r["backoff_s"] for r in rows] == [2.0, 4.0]
    assert {r["error_kind"] for r in rows} == {"vendor"}


def test_backoff_resets_after_success(tmp_path):
    calls = {"n": 0}

    async def synth(text):
        calls["n"] += 1
        if calls["n"] == 1:
            e = Exception()
            e.code = 429
            raise e
        return {"first_audio_ms": 10.0, "audio_bytes": 1}

    clock = {"t": 0.0}

    async def go():
        tee = shadow_tts.ShadowTee(synth, "cand", share=1.0, streams=1, backoff_s=1.0,
                                   clock=lambda: clock["t"])
        await tee.start()
        for i in range(2):
            assert tee.offer("c", i, "hi")
            while tee.counts["done"] <= i:
                await asyncio.sleep(0.005)
            if i == 0:
                assert tee._delay == 2.0
            clock["t"] += 5
        await tee.stop()
        return tee

    assert asyncio.run(go())._delay == 1.0


def test_empty_audio_is_a_vendor_error(tmp_path):
    async def synth(text):
        return {"first_audio_ms": None, "audio_bytes": 0}

    rows = asyncio.run(_drain(synth, tmp_path, n=2))
    assert {r["error_kind"] for r in rows} == {"vendor"}


def test_kill_switch(monkeypatch):
    tee = shadow_tts.ShadowTee(None, "cand", share=1.0)
    monkeypatch.setenv("PG_SHADOW_OFF", "1")
    assert tee.offer("c", 1, "hi") is False
    monkeypatch.delenv("PG_SHADOW_OFF")
    tee.enabled = False
    assert tee.offer("c", 1, "hi") is False
    assert tee.counts["offered"] == 0


def test_sampling_share_is_stable():
    tee = shadow_tts.ShadowTee(None, "cand", share=0.15)
    picks = [tee.sampled(f"call-{i}", t) for i in range(2000) for t in range(5)]
    assert abs(sum(picks) / len(picks) - 0.15) < 0.01
    assert picks == [tee.sampled(f"call-{i}", t) for i in range(2000) for t in range(5)]


def test_load_at_twice_peak_live_p90_within_10_ms(tmp_path):
    """200 concurrent calls (2x a 100-call peak), 6 turns each. The incumbent's live TTS
    takes 30 ms. The shadow vendor is slow (400 ms) and one in five requests is refused
    with 429. Live P90 with shadow on must stay within 10 ms of shadow off."""
    peak, turns = 100, 6

    async def live(tee):
        lat = []

        async def call(cid):
            for t in range(turns):
                t0 = asyncio.get_running_loop().time()
                if tee is not None:
                    tee.offer(f"c{cid}", t, "Your payment of 4,500 rupees is due on the 5th.")
                await asyncio.sleep(0.03)  # incumbent TTS, first audio
                lat.append((asyncio.get_running_loop().time() - t0) * 1000)
                await asyncio.sleep(0.005)

        await asyncio.gather(*(call(i) for i in range(2 * peak)))
        return lat

    n = {"i": 0}

    async def slow(text):
        n["i"] += 1
        await asyncio.sleep(0.4)
        if n["i"] % 5 == 0:
            e = Exception("too many")
            e.status = 429
            raise e
        return {"first_audio_ms": 400.0, "audio_bytes": 3200}

    async def go():
        off = await live(None)
        tee = shadow_tts.ShadowTee(slow, "cand", share=0.15, queue_size=64, streams=8,
                                   backoff_s=0.05, log_path=str(tmp_path / "s.jsonl"))
        await tee.start()
        on = await live(tee)
        await tee.stop()
        return off, on, tee

    off, on, tee = asyncio.run(go())
    assert tee.counts["offered"] > 100
    assert percentile(on, 90) - percentile(off, 90) <= 10


# --- routing hook ----------------------------------------------------------------------------

def _router(tmp_path, cfg, monkeypatch, clock=None):
    monkeypatch.delenv("PG_ROUTING", raising=False)
    p = tmp_path / "routing.json"
    p.write_text(json.dumps(cfg))
    return p, routing.Router(str(p), clock=clock or (lambda: 0.0))


CFG = {"key": "pg_tts", "incumbent": "inc", "candidate": "cand", "share": 0.25, "salt": "s1"}


def test_routing_share_within_one_point(tmp_path, monkeypatch):
    for share in (0.05, 0.25, 0.5):
        _, r = _router(tmp_path, {**CFG, "share": share}, monkeypatch)
        got = sum(r.choose(f"call-{i}", {}) == "cand" for i in range(10_000)) / 10_000
        assert abs(got - share) <= 0.01, share


def test_every_call_keeps_one_vendor(tmp_path, monkeypatch):
    clock = {"t": 0.0}
    p, r = _router(tmp_path, CFG, monkeypatch, lambda: clock["t"])
    metas = {f"call-{i}": {} for i in range(400)}
    first = {cid: r.choose(cid, m) for cid, m in metas.items()}
    assert {first[c] == r.choose(c, metas[c]) for c in metas} == {True}  # same call, again
    p.write_text(json.dumps({**CFG, "share": 0.9}))
    clock["t"] = 31.0
    assert all(r.choose(c, metas[c]) == first[c] for c in metas)  # a running call holds
    assert all(metas[c]["pg_tts"] == first[c] for c in metas)


def test_revert_within_60_seconds(tmp_path, monkeypatch):
    clock = {"t": 0.0}
    p, r = _router(tmp_path, CFG, monkeypatch, lambda: clock["t"])
    r.choose("warm", {})
    clock["t"] = 5.0
    p.write_text(json.dumps({**CFG, "force": "inc"}))
    for t in range(5, 66):
        clock["t"] = float(t)
        if all(r.choose(f"new-{t}-{i}", {}) == "inc" for i in range(500)):
            break
    assert clock["t"] - 5.0 <= 60.0


def test_share_zero_reverts_too(tmp_path, monkeypatch):
    clock = {"t": 0.0}
    p, r = _router(tmp_path, CFG, monkeypatch, lambda: clock["t"])
    r.choose("warm", {})
    p.write_text(json.dumps({**CFG, "share": 0}))
    clock["t"] = 30.0
    assert {r.choose(f"n{i}", {}) for i in range(1000)} == {"inc"}


@pytest.mark.parametrize("bad", ["{not json", json.dumps({**CFG, "share": 7}),
                                 json.dumps({"share": 0.5})])
def test_bad_config_keeps_last_good(tmp_path, monkeypatch, bad):
    clock = {"t": 0.0}
    p, r = _router(tmp_path, CFG, monkeypatch, lambda: clock["t"])
    assert r.config()["share"] == 0.25
    p.write_text(bad)
    clock["t"] = 40.0
    assert r.config()["share"] == 0.25


def test_env_config_wins(tmp_path, monkeypatch):
    _, r = _router(tmp_path, CFG, monkeypatch)
    monkeypatch.setenv("PG_ROUTING", json.dumps({**CFG, "force": "cand"}))
    r2 = routing.Router(str(tmp_path / "routing.json"))
    assert r2.choose("x", {}) == "cand"


def test_route_check_cli():
    res = _run("route", "check", "--config", G / "routing.json")
    assert res.exit_code == 0, res.output
    assert f"{EXP['routing']['over_10000'] * 100:.2f}%" in res.output


def test_route_check_fails_off_target(tmp_path, monkeypatch):
    monkeypatch.delenv("PG_ROUTING", raising=False)
    p = tmp_path / "r.json"
    p.write_text(json.dumps({**CFG, "share": 0.25}))
    assert _run("route", "check", "--config", p, "--ids", 40).exit_code == 1


# --- gates that fail --------------------------------------------------------------------------

def test_shadow_gate_failures(cards):
    live = [c for c in cards if c["stage"] == "shadow"]
    shadow = load_shadow(G / "shadow.jsonl")
    bad = [{**r, "error_kind": "vendor"} if i < 6 else r for i, r in enumerate(shadow)]
    bad[7] = {**bad[7], "close_code": 4029}
    s = shadow_summary(bad, live, {"shadow_min_turns": 50})
    assert set(s["failed"]) == {"TTS vendor errors, excluding client hang-ups",
                                "Connection-limit closes (1008, 4029, 429)"}
    assert not s["open_canary"]
    slow = json.loads(json.dumps(live))
    for c in slow:
        for t in c["turn_timings"]:
            if t["shadow"]:
                t["v2v_ms"] += 20
    s = shadow_summary(shadow, slow, {"shadow_min_turns": 50})
    assert s["failed"] == ["Live latency change caused by shadow"]


def _shift(cards, field, fn):
    out = json.loads(json.dumps([{k: v for k, v in c.items()} for c in cards]))
    for c in out:
        if c["route"].get("vendor") == "murf":
            fn(c)
    return out


def test_canary_gate_failures(cards):
    def slow(c):
        for t in c["turn_timings"]:
            t["v2v_ms"] += 300

    def incomplete(c):
        c["completed"] = False

    def errors(c):
        c["vendor_errors"]["tts"] += 1

    def early(c):
        c["client_hangup"], c["duration_s"] = True, 4.0

    for fn, name in ((slow, "Voice-to-voice latency, P90"), (incomplete, "Call completion"),
                     (errors, "Vendor errors, excluding hang-ups"),
                     (early, "Early hang-ups (first 10 s)")):
        s = canary_summary(_shift(cards, None, fn), "pg_tts", "elevenlabs", "murf")
        assert name in s["failed"], name


def test_canary_latency_gate_edge(cards):
    def plus(ms):
        def f(c):
            for t in c["turn_timings"]:
                t["v2v_ms"] = 900 + ms
        return f

    ok = canary_summary(_shift(cards, None, plus(50)), "pg_tts", "elevenlabs", "murf")
    bad = canary_summary(_shift(cards, None, plus(51)), "pg_tts", "elevenlabs", "murf")
    assert "Voice-to-voice latency, P90" not in ok["failed"]
    assert "Voice-to-voice latency, P90" in bad["failed"]


def test_stage_ready_after_time_and_volume(cards):
    s = canary_summary(cards, "pg_tts", "elevenlabs", "murf",
                       gates={"stages": {"canary-25": {"hours": 10, "calls": 25}}})
    assert s["stage_ready"]
    s = canary_summary(cards, "pg_tts", "elevenlabs", "murf",
                       gates={"stages": {"canary-25": {"hours": 10, "calls": 26}}})
    assert not s["stage_ready"]


def test_records_validate(tmp_path):
    p = tmp_path / "s.jsonl"
    p.write_text('{"call_id": "x"}\n')
    with pytest.raises(RecordError):
        load_scorecards(p)
    p.write_text("not json\n")
    with pytest.raises(RecordError):
        load_scorecards(p)


# --- CLI and reports -------------------------------------------------------------------------

LAT = ["--stage", "canary-5", "--stage", "canary-25", "--role", "elevenlabs+deepgram=incumbents",
       "--role", "murf+deepgram=leaders", "--label", "elevenlabs+deepgram=ElevenLabs + Deepgram",
       "--label", "murf+deepgram=Falcon + Deepgram"]


@pytest.fixture(scope="module")
def reports(tmp_path_factory):
    out = tmp_path_factory.mktemp("live")
    sc = G / "scorecards.jsonl"
    res = [
        _run("live", "shadow", "--shadow", G / "shadow.jsonl", "--scorecards", sc,
             "--key-limit", 200, "--label", "murf=Falcon", "--path", G, "--out", out),
        _run("live", "canary", "--scorecards", sc, "--incumbent", "elevenlabs", "--candidate",
             "murf", "--outcome", "promise_to_pay", "--label", "murf=Falcon", "--label",
             "elevenlabs=ElevenLabs", "--path", G, "--out", out),
        _run("live", "latency", "--scorecards", sc, *LAT, "--path", G, "--out", out),
        _run("live", "scorecard", "c25-5000", "--scorecards", sc, "--path", G, "--out", out)]
    for r in res:
        assert r.exit_code == 0, r.output
    return out


@pytest.mark.parametrize("page", ["Shadow", "Canary", "Latency", "Scorecard"])
def test_reports_share_the_mock_structure(reports, page):
    mine = _text((reports / f"{page}.html").read_text())
    mock = _text((MOCKS / f"{page}.html").read_text())
    needles = {
        "Shadow": ["Stage 6 · Shadow: the leaders beside 15% of live turns", "Sampled turns",
                   "Peak concurrency", "Shadow key", "Limit closes", "1008, 4029, 429",
                   "Effect on live calls", "P90 voice-to-voice", "Gates to open the canary",
                   "Incumbents (live)", "Leaders (shadow)", "Counted apart",
                   "Open latency and errors", "Not shadowed",
                   "TTS vendor errors, excluding client hang-ups",
                   "Live latency change caused by shadow"],
        "Canary": ["Stage 7 · Canary: 25% of calls on the TTS leader",
                   "Gates, canary against control", "Stages so far", "Canary calls",
                   "Control calls", "Voice-to-voice latency, P90", "Call completion",
                   "Early hang-ups (first 10 s)", "Vendor errors, excluding hang-ups",
                   "Promise-to-pay rate", "Too early", "All pass",
                   "The routing hook reads pg_tts at call start; each call keeps one vendor"],
        "Latency": ["Latency and errors: end to end and by component", "Where the time goes, P50",
                    "Component (ms)", "Voice-to-voice, end to end",
                    "Background voice cancellation", "Error rates by component",
                    "Turns that failed end to end", "Client hang-ups (not vendor errors)",
                    "Language: all", "Arm: TTS + STT", "Turns failed end to end"],
        "Scorecard": ["Call scorecard: one line per call, written when it ends", "Caller said",
                      "Endpoint ms", "STT final ms", "LLM first token ms", "TTS first audio ms",
                      "Voice-to-voice ms", "Record as written (scorecards.jsonl)",
                      "Started (IST)", "Barge-in, stop 84 ms"]}[page]
    for n in needles:
        assert n in mine, (page, n)
        assert n in mock, (page, n, "mock")


def test_reports_show_no_prices_and_mask_digits(reports):
    for f in reports.glob("*.html"):
        t = _text(f.read_text()).lower()
        for word in ("price", "cost", "$", "₹", "invoice", "per minute", "per char"):
            assert word not in t, (f.name, word)
    card = (reports / "Scorecard.html").read_text()
    assert "98765" not in card and "43210" not in card


def test_report_numbers(reports):
    sh = _text((reports / "Shadow.html").read_text())
    assert "8 / 200" in sh and "+4 ms" in sh and "15% of 400" in sh
    ca = _text((reports / "Canary.html").read_text())
    assert "Hold at 25% until 7 days and 5,000 calls" in ca
    assert "reverts by setting pg_tts to elevenlabs" in ca
    la = _text((reports / "Latency.html").read_text())
    assert "190 ms faster at P50" in la and "40 ms added by BVC" in la
    assert "TTS is the largest saving" in la
    js = json.loads((reports / "canary.json").read_text())
    assert js["canary_calls"] == EXP["canary"]["canary_calls"]


def test_shadow_cli_closed_without_volume(tmp_path):
    plan = tmp_path / "proving-ground.toml"
    plan.write_text('[agent]\nname = "a"\n')
    res = _run("live", "shadow", "--shadow", G / "shadow.jsonl", "--scorecards",
               G / "scorecards.jsonl", "--path", tmp_path, "--out", tmp_path / "o")
    assert res.exit_code == 0
    assert "not enough shadow traffic" in res.output
    assert "Keep it running" in _text((tmp_path / "o/Shadow.html").read_text())


def test_canary_cli_exits_1_on_a_failed_gate(tmp_path, cards):
    def slow(c):
        for t in c["turn_timings"]:
            t["v2v_ms"] += 300

    p = tmp_path / "sc.jsonl"
    p.write_text("".join(json.dumps({k: v for k, v in c.items() if k != "_start"}) + "\n"
                         for c in _shift(cards, None, slow)))
    res = _run("live", "canary", "--scorecards", p, "--incumbent", "elevenlabs",
               "--candidate", "murf", "--path", G, "--out", tmp_path / "o")
    assert res.exit_code == 1
    assert "revert by setting pg_tts to elevenlabs" in res.output
    assert "Revert now" in _text((tmp_path / "o/Canary.html").read_text())


def test_shadow_cli_exits_1_on_a_failed_gate(tmp_path):
    rows = [json.loads(x) for x in (G / "shadow.jsonl").read_text().splitlines()]
    rows[0]["close_code"] = 1008
    p = tmp_path / "sh.jsonl"
    p.write_text("".join(json.dumps(r) + "\n" for r in rows))
    res = _run("live", "shadow", "--shadow", p, "--scorecards", G / "scorecards.jsonl",
               "--path", G, "--out", tmp_path / "o")
    assert res.exit_code == 1


def test_records_carry_no_audio_or_keys():
    for line in (G / "scorecards.jsonl").read_text().splitlines()[:5]:
        rec = json.loads(line)
        assert not re.search(r"key|token|secret|audio_b64|pcm", json.dumps(list(rec)), re.I)


# --- Pipecat ---------------------------------------------------------------------------------

def test_pipecat_shadow_tap_and_synth(tmp_path):
    pytest.importorskip("pipecat")
    from pipecat.frames import frames as F  # noqa: N812
    from pipecat.services.tts_service import TTSService

    class FakeTTS(TTSService):
        def __init__(self):
            super().__init__(sample_rate=16000)

        async def run_tts(self, text, *args, **kwargs):
            await asyncio.sleep(0.05)
            yield F.TTSAudioRawFrame(audio=b"\0\0" * 1600, sample_rate=16000,
                                     num_channels=1)

    synth = shadow_tts.pipecat_synth(FakeTTS, idle_s=0.3, max_s=5)

    async def go():
        result = await synth("hello there")
        tee = shadow_tts.ShadowTee(synth, "fake", share=1.0, log_path=str(tmp_path / "s.jsonl"))
        await tee.start()
        tap = shadow_tts.ShadowTap(tee, "call-1")
        pushed = []

        async def push(frame, direction=None):
            pushed.append(frame)

        tap.push_frame = push
        from pipecat.processors.frame_processor import FrameDirection

        for f in (F.LLMFullResponseStartFrame(), F.LLMTextFrame("hi "),
                  F.LLMTextFrame("there"), F.LLMFullResponseEndFrame()):
            await tap.process_frame(f, FrameDirection.DOWNSTREAM)
        for _ in range(100):
            if tee.counts["done"]:
                break
            await asyncio.sleep(0.05)
        await tee.stop()
        return result, pushed, tee

    result, pushed, tee = asyncio.run(go())
    assert result["audio_bytes"] > 0 and result["first_audio_ms"] is not None
    assert len(pushed) == 4  # every frame passes through first
    assert tee.counts["queued"] == 1



def test_shadow_needs_the_hours_too(cards):
    live = [c for c in cards if c["stage"] == "shadow"]
    shadow = load_shadow(G / "shadow.jsonl")
    assert shadow_summary(shadow, live, {"shadow_min_turns": 50,
                                         "shadow_min_hours": 50})["open_canary"]
    assert not shadow_summary(shadow, live, {"shadow_min_turns": 50,
                                             "shadow_min_hours": 51})["open_canary"]


def test_stage_needs_the_hours_too(cards):
    s = canary_summary(cards, "pg_tts", "elevenlabs", "murf",
                       gates={"stages": {"canary-25": {"hours": 11, "calls": 25}}})
    assert not s["stage_ready"]
