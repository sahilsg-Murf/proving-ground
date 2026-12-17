"""Pipecat observer that writes the Proving Ground export. Copy into the agent repo.

It only watches frames; it never changes them. Vendor and voice labels come from the
service objects the bot really built, so a fallback or a stale config shows up.
"""

from __future__ import annotations

import time

from pipecat.frames.frames import (
    BotStartedSpeakingFrame,
    BotStoppedSpeakingFrame,
    LLMFullResponseStartFrame,
    LLMTextFrame,
    TranscriptionFrame,
    TTSTextFrame,
    VADUserStartedSpeakingFrame,
    VADUserStoppedSpeakingFrame,
)
from pipecat.observers.base_observer import BaseObserver, FramePushed

from proving_ground.export.audio import write_wav
from proving_ground.export.writer import TurnWriter


def _vendor(service) -> str | None:
    parts = type(service).__module__.split(".")
    return parts[2] if len(parts) > 2 and parts[:2] == ["pipecat", "services"] else parts[0]


def _setting(service, *names):
    for name in names:
        value = getattr(service, name, None) or getattr(getattr(service, "_settings", None),
                                                        name, None)
        if value:
            return str(value)
    return None


class TimingObserver(BaseObserver):
    def __init__(self, export_dir: str, call_id: str, stt=None, tts=None):
        super().__init__()
        self.writer = TurnWriter(export_dir, call_id, call_started_at=time.time())
        self.stt, self.tts = stt, tts
        self._seen: set[int] = set()
        self._caller: dict = {}
        self._agent: dict = {}
        self._llm_first = None
        self._llm_open = False

    def _labels(self) -> tuple[dict, dict]:
        stt = {"stt_vendor": _vendor(self.stt), "stt_model": _setting(self.stt, "model_name",
                                                                       "model")} if self.stt else {}
        tts = {"tts_vendor": _vendor(self.tts), "tts_model": _setting(self.tts, "model_name",
                                                                       "model"),
               "tts_voice": _setting(self.tts, "voice_id", "voice")} if self.tts else {}
        return stt, tts

    async def on_push_frame(self, data: FramePushed):
        frame = data.frame
        if frame.id in self._seen:
            return
        self._seen.add(frame.id)
        now = time.time()
        stt, tts = self._labels()
        if isinstance(frame, VADUserStartedSpeakingFrame):
            self._flush_caller(stt)  # the caller spoke again before the bot answered
            self._caller = {"start": frame.timestamp - frame.start_secs, "text": []}
        elif isinstance(frame, VADUserStoppedSpeakingFrame) and self._caller:
            self._caller["end"] = frame.timestamp - frame.stop_secs
        elif isinstance(frame, TranscriptionFrame) and self._caller:
            self._caller["text"].append(frame.text)
            self._caller["stt_final_at"] = now
        elif isinstance(frame, LLMFullResponseStartFrame):
            self._llm_open, self._llm_first = True, None
        elif isinstance(frame, LLMTextFrame) and self._llm_open and self._llm_first is None:
            self._llm_first = now
        elif isinstance(frame, BotStartedSpeakingFrame):
            self._flush_caller(stt)
            self._agent = {"start": now, "text": []}
        elif isinstance(frame, TTSTextFrame) and self._agent:
            self._agent["text"].append(frame.text)
        elif isinstance(frame, BotStoppedSpeakingFrame) and self._agent:
            a, self._agent = self._agent, {}
            self.writer.agent_turn(start=a["start"], end=now, text=" ".join(a["text"]),
                                   tts_first_audio_at=a["start"],
                                   llm_first_token_at=self._llm_first, **tts)

    def _flush_caller(self, stt: dict) -> None:
        c, self._caller = self._caller, {}
        if c.get("end"):
            self.writer.caller_turn(start=c["start"], end=c["end"], text=" ".join(c["text"]),
                                    stt_final_at=c.get("stt_final_at"), **stt)

    def save_audio(self, user_audio: bytes, bot_audio: bytes, sample_rate: int) -> None:
        stt, _ = self._labels()
        self._flush_caller(stt)
        write_wav(self.writer.audio_path("caller"), user_audio, sample_rate)
        write_wav(self.writer.audio_path("agent"), bot_audio, sample_rate)
