"""The Pipecat timing recipe writes a valid export (skipped without Pipecat)."""

import asyncio
import sys
import time

import pytest

from proving_ground.export import load_turns, validate_export

from .conftest import ROOT


def test_pipecat_timing_observer_writes_a_valid_export(tmp_path, monkeypatch):
    pytest.importorskip("pipecat")
    from pipecat.frames import frames as F  # noqa: N812
    from pipecat.observers.base_observer import FramePushed
    from pipecat.processors.frame_processor import FrameDirection

    monkeypatch.syspath_prepend(str(ROOT / "skill" / "recipes" / "pipecat"))
    sys.modules.pop("timing_observer", None)
    from timing_observer import TimingObserver

    class DeepgramSTTService:
        model_name = "nova-3"

    DeepgramSTTService.__module__ = "pipecat.services.deepgram.stt"

    class MurfTTSService:
        voice_id, model_name = "hi-IN-ayushi", "falcon-2.1"

    MurfTTSService.__module__ = "pipecat.services.murf.tts"

    async def scenario():
        obs = TimingObserver(str(tmp_path), "c-1", stt=DeepgramSTTService(),
                             tts=MurfTTSService())
        t = time.time()
        obs.writer.call_started_at = t - 10

        async def push(frame):
            await obs.on_push_frame(FramePushed(source=None, destination=None, frame=frame,
                                                direction=FrameDirection.DOWNSTREAM,
                                                timestamp=0))

        for start, stop, text in ((t - 8, t - 7, "one"), (t - 5, t - 4, "haan ji")):
            await push(F.VADUserStartedSpeakingFrame(start_secs=0.2, timestamp=start))
            await push(F.VADUserStoppedSpeakingFrame(stop_secs=0.5, timestamp=stop))
            await push(F.TranscriptionFrame(text, "u", "ts"))
        await push(F.LLMFullResponseStartFrame())
        await push(F.LLMTextFrame("ठीक"))
        await push(F.BotStartedSpeakingFrame())
        await push(F.TTSTextFrame("ठीक है", "sentence"))
        await push(F.BotStoppedSpeakingFrame())
        obs.save_audio(b"\0\0" * 8000 * 11, b"\0\0" * 8000 * 11, 8000)

    asyncio.run(scenario())
    summary = validate_export(tmp_path)
    assert summary.ok and not summary.issues, summary.issues
    turns = load_turns(tmp_path)
    assert [(t.speaker, t.text) for t in turns] == [
        ("caller", "one"), ("caller", "haan ji"), ("agent", "ठीक है")]
    caller = turns[1]
    assert caller.offset == pytest.approx(4.8, abs=0.01)  # VAD start minus start_secs
    assert caller.end - caller.call_started_at == pytest.approx(5.5, abs=0.01)
    assert caller.stt_vendor == "deepgram" and caller.stt_model == "nova-3"
    agent = turns[2]
    assert (agent.tts_vendor, agent.tts_voice, agent.tts_model) == ("murf", "hi-IN-ayushi",
                                                                    "falcon-2.1")
    assert agent.llm_first_token_at is not None
