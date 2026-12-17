"""The simulated caller's voice, passed through an 8 kHz phone-line filter.

Pipecat Evals builds the caller's TTS from the scenario's ``user.speech`` block; ``pg sim
suite`` writes ``factory: sim_voice.line_filtered`` with the real voice under ``inner``::

    speech:
      factory: sim_voice.line_filtered
      inner: {service: kokoro, voice: hf_alpha, language: hi}

Put this file on the harness's import path (the folder you run ``pipecat eval suite``
from). Each utterance is band-passed to 300-3400 Hz, carried at 8 kHz through a mu-law
round trip, and returned at the inner service's rate. Needs ``proving-ground`` installed
in the same environment. The inner voice must come from a vendor outside the test.
"""

from __future__ import annotations

import importlib


def _inner(cfg: dict):
    inner = dict(cfg.get("inner") or {})
    if inner.get("factory"):
        module, _, attr = inner["factory"].rpartition(".")
        return getattr(importlib.import_module(module), attr)(inner)
    if str(inner.get("service", "")).lower() == "kokoro":
        from pipecat.evals.services import kokoro_service

        return kokoro_service(inner)
    raise ValueError("sim_voice.line_filtered needs inner: {service: kokoro, ...} or "
                     "inner: {factory: module.func, ...}")


def wrap(service):
    """Make ``service`` line-filter every utterance it speaks."""
    from pipecat.frames.frames import TTSAudioRawFrame

    from proving_ground.sim.line import LINE_RATE, line_filter
    from proving_ground.tts.render import resample

    original = service.run_tts

    async def run_tts(text, context_id=None):
        audio, rate, rest = bytearray(), None, []
        async for frame in original(text, context_id):
            if isinstance(frame, TTSAudioRawFrame):
                audio.extend(frame.audio)
                rate = frame.sample_rate
            else:
                rest.append(frame)
        head = [f for f in rest if type(f).__name__ != "TTSStoppedFrame"]
        tail = [f for f in rest if type(f).__name__ == "TTSStoppedFrame"]
        for f in head:
            yield f
        if audio:
            line = line_filter(bytes(audio), rate)
            yield TTSAudioRawFrame(resample(line, LINE_RATE, rate), rate, 1)
        for f in tail:
            yield f

    service.run_tts = run_tts
    return service


def line_filtered(cfg: dict):
    return wrap(_inner(cfg))
