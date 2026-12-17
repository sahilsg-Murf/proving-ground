"""Unit tests for single checks, on hand-built services."""

import pytest

from proving_ground.catalog import load_catalog
from proving_ground.setup import engine
from proving_ground.setup.model import FieldValue, Location, ServiceConfig


def profile(**kw):
    base = dict(line=("mulaw", 8000), line_source="test", languages={"hi", "en"},
                language_source="test", scripts={"hi": {"devanagari"}}, geos={"in"},
                regions=["ap-south-1"], peak=100, preemptive=False, main_language="hi")
    base.update(kw)
    return engine.AgentProfile(**base)


def svc(arm, vendor, binding, transport="websocket", framework="livekit", **fields):
    return ServiceConfig(
        id=f"{arm}:{vendor}:x.py:1", arm=arm, vendor=vendor, binding=binding,
        framework=framework, transport=transport,
        fields={k: FieldValue(value=v, raw=repr(v)) for k, v in fields.items()},
        location=Location("x.py", 1, "entrypoint"),
    )


@pytest.fixture(scope="module")
def cat():
    return load_catalog()


def run(cat, check_id, s, prof=None):
    spec = cat.spec(s.arm, s.vendor)
    fn = next(f for arm in engine.CHECKS.values() for cid, _, f in arm if cid == check_id)
    return fn(s, spec, cat, prof or profile())


def test_stt_region_fails_on_far_host_when_near_one_is_open(cat):
    s = svc("stt", "deepgram", "livekit.plugins.deepgram.STT",
            host="wss://api.eu.deepgram.com/v1/listen")
    assert run(cat, "stt.region", s, profile(geos={"us"}, regions=["us-east-1"])).status == "fail"
    assert run(cat, "stt.region", s, profile(geos={"eu"}, regions=["eu-west-1"])).status == "pass"


def test_region_unknown_without_agent_region(cat):
    s = svc("stt", "deepgram", "livekit.plugins.deepgram.STT")
    assert run(cat, "stt.region", s, profile(geos=set(), regions=[])).status == "unknown"


def test_region_restricted_host_does_not_fail(cat):
    s = svc("tts", "elevenlabs", "livekit.plugins.elevenlabs.TTS")
    r = run(cat, "tts.region", s)
    assert r.status == "pass" and "data residency" in r.note


def test_stt_connection_per_turn_fails(cat):
    s = svc("stt", "deepgram", "livekit.plugins.deepgram.STT")
    s.per_turn, s.per_turn_in = True, "on_user_turn"
    r = run(cat, "stt.connection", s)
    assert r.status == "fail" and "on_user_turn" in r.note
    s.per_turn = False
    assert run(cat, "stt.connection", s).status == "pass"


def test_tts_streaming_wrapped_in_stream_adapter_fails(cat):
    s = svc("tts", "cartesia", "livekit.plugins.cartesia.TTS")
    s.wrapped_by = "StreamAdapter"
    assert run(cat, "tts.streaming", s).status == "fail"


def test_format_parses_vendor_format_strings(cat):
    s = svc("tts", "elevenlabs", "livekit.plugins.elevenlabs.TTS", format="ulaw_8000")
    assert run(cat, "tts.format", s).status == "pass"
    s = svc("tts", "elevenlabs", "livekit.plugins.elevenlabs.TTS", format="mp3_22050_32")
    r = run(cat, "tts.format", s)
    assert r.status == "fail" and "22.05k" in r.note


def test_format_uses_binding_default_when_unset(cat):
    s = svc("tts", "elevenlabs", "livekit.plugins.elevenlabs.TTS")
    assert run(cat, "tts.format", s).status == "fail"  # default mp3_22050_32


def test_format_unknown_line(cat):
    s = svc("tts", "cartesia", "livekit.plugins.cartesia.TTS", sample_rate=8000)
    assert run(cat, "tts.format", s, profile(line=None)).status == "unknown"


def test_locale_from_voice_id(cat):
    s = svc("tts", "murf", "livekit.plugins.murf.TTS", voice="en-IN-isha", model="falcon-2.1")
    r = run(cat, "tts.locale", s)
    assert r.status == "fail" and r.note == "en-IN→hi-IN"


def test_script_decision_recorded_in_plan_clears_decide(cat):
    s = svc("tts", "murf", "livekit.plugins.murf.TTS", voice="hi-IN-ayushi", model="falcon-2.1")
    roman = profile(scripts={"hi": {"latin"}})
    assert run(cat, "tts.script", s, roman).status == "decide"
    decided = profile(scripts={"hi": {"latin"}}, tts_scripts={"hi": {"devanagari"}})
    assert run(cat, "tts.script", s, decided).status == "pass"


def test_vendor_without_script_rule_passes(cat):
    s = svc("tts", "cartesia", "livekit.plugins.cartesia.TTS", language="hi")
    assert run(cat, "tts.script", s, profile(scripts={"hi": {"latin"}})).status == "pass"


def test_concurrency_doubles_for_preemptive_generation(cat):
    s = svc("tts", "cartesia", "livekit.plugins.cartesia.TTS")
    s.account_concurrency = 150
    assert run(cat, "tts.concurrency", s).status == "pass"
    assert run(cat, "tts.concurrency", s, profile(preemptive=True)).status == "fail"


def test_language_hint_code_mixing_is_vendor_data(cat):
    sarvam = svc("stt", "sarvam", "pipecat.services.sarvam.SarvamSTTService",
                 framework="pipecat", language="hi-IN")
    deepgram = svc("stt", "deepgram", "livekit.plugins.deepgram.STT", language="hi")
    assert run(cat, "stt.language_hints", sarvam).status == "pass"
    assert run(cat, "stt.language_hints", deepgram).status == "fail"


def test_language_hint_unset_reports_default(cat):
    s = svc("stt", "deepgram", "livekit.plugins.deepgram.STT")
    r = run(cat, "stt.language_hints", s)
    assert r.status == "fail" and "default en" in r.note


def test_keywords_na_where_unsupported(cat):
    s = svc("stt", "sarvam", "pipecat.services.sarvam.SarvamSTTService", framework="pipecat")
    assert run(cat, "stt.keywords", s).status == "na"


def test_partials_off_fails(cat):
    s = svc("stt", "deepgram", "livekit.plugins.deepgram.STT", interim=False)
    r = run(cat, "stt.streaming", s)
    assert r.status == "fail" and r.note == "partials off"


@pytest.mark.parametrize("value,expected", [
    ("pcm_mulaw", "mulaw"), ("linear16", "pcm"), ("ULAW", "mulaw"), ("pcm_s16le", "pcm"),
    ("alaw", "alaw"), ("nonsense", None),
])
def test_encoding_normalisation(value, expected):
    assert engine.norm_encoding(value) == expected


def test_mark_fixed_needs_a_pass_now():
    results = [engine.CheckResult("tts.format", "tts:murf:plan:1", "fail", "PCM 24k")]
    baseline = [{"check": "tts.format", "service": "tts:murf:plan:3", "status": "fail",
                 "note": "PCM 24k"}]
    engine.mark_fixed(results, baseline)
    assert results[0].status == "fail"
    results[0].status = "pass"
    engine.mark_fixed(results, baseline)
    assert results[0].status == "fixed" and results[0].was == "PCM 24k"
