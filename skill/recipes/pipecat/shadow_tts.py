"""Sampled TTS shadow for Pipecat (PR 4). Copy into the agent repo.

The candidate TTS hears a sample of live agent turns on a separate key; its audio is
dropped and only its timing and errors are kept. Callers hear only the incumbent.

    tee = ShadowTee(pipecat_synth(lambda: CandidateTTS(api_key=shadow_key, ...)),
                    vendor="<candidate>", share=0.15, log_path="shadow.jsonl")
    await tee.start()
    pipeline = Pipeline([..., llm, ShadowTap(tee, call_id), tts, transport.output(), ...])

Safety rules, each tested:
- the live path never awaits shadow work: ``offer`` is a plain function that queues and
  returns, and a full queue drops the turn;
- the queue and the number of shadow streams are bounded;
- 429, 1008 and 4029 pause shadow with exponential backoff;
- ``PG_SHADOW_OFF=1`` (or ``tee.enabled = False``) stops new shadow work at once;
- client hang-ups are recorded apart from vendor errors.
Use a shadow key with its own quota, never the production key.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import os
import time

LIMIT_CODES = {429, 1008, 4029}
HANGUP = (BrokenPipeError, ConnectionResetError)  # the client went away, not the vendor


def error_code(exc: BaseException) -> int | None:
    for attr in ("code", "status", "status_code", "rcvd_code"):
        v = getattr(exc, attr, None)
        if isinstance(v, int):
            return v
    rcvd = getattr(exc, "rcvd", None)
    return getattr(rcvd, "code", None)


class ShadowTee:
    def __init__(self, synth, vendor: str, share: float = 0.15, queue_size: int = 64,
                 streams: int = 4, log_path: str | None = None, salt: str = "pg-shadow",
                 backoff_s: float = 1.0, backoff_max_s: float = 60.0, clock=time.monotonic):
        self.synth, self.vendor, self.share = synth, vendor, share
        self.queue: asyncio.Queue = asyncio.Queue(maxsize=queue_size)
        self.streams, self.log_path, self.salt, self.clock = streams, log_path, salt, clock
        self.backoff_s, self.backoff_max_s = backoff_s, backoff_max_s
        self.enabled = True
        self.paused_until = 0.0
        self._delay = backoff_s
        self._workers: list[asyncio.Task] = []
        self.inflight = 0
        self.counts = {"offered": 0, "queued": 0, "dropped": 0, "paused": 0, "done": 0}

    def sampled(self, call_id: str, turn: int) -> bool:
        h = hashlib.sha256(f"{self.salt}:{call_id}:{turn}".encode()).hexdigest()
        return int(h[:15], 16) / 16 ** 15 < self.share

    def offer(self, call_id: str, turn: int, text: str) -> bool:
        """Called on the live path. Never blocks, never raises."""
        try:
            if not self.enabled or os.getenv("PG_SHADOW_OFF") == "1" or not text.strip():
                return False
            if not self.sampled(call_id, turn):
                return False
            self.counts["offered"] += 1
            if self.clock() < self.paused_until:
                self.counts["paused"] += 1
                return False
            self.queue.put_nowait((call_id, turn, text, self.clock()))
            self.counts["queued"] += 1
            return True
        except asyncio.QueueFull:
            self.counts["dropped"] += 1
            return False
        except Exception:  # noqa: BLE001 - the live call must never see a shadow fault
            return False

    async def start(self) -> None:
        self._workers = [asyncio.create_task(self._work()) for _ in range(self.streams)]

    async def stop(self) -> None:
        for w in self._workers:
            w.cancel()
        for w in self._workers:
            with contextlib.suppress(asyncio.CancelledError):
                await w
        self._workers = []

    async def _work(self) -> None:
        while True:
            call_id, turn, text, queued_at = await self.queue.get()
            row = {"call_id": call_id, "turn": turn, "vendor": self.vendor, "arm": "tts",
                   "at": round(time.time(), 3), "queued_ms": round((self.clock() - queued_at)
                                                                   * 1000, 1)}
            self.inflight += 1
            row["inflight"] = self.inflight
            try:
                result = await self.synth(text)
                row.update(first_audio_ms=result.get("first_audio_ms"), error_kind=None,
                           close_code=None)
                if not result.get("audio_bytes"):
                    row["error_kind"] = "vendor"  # empty audio is a vendor error
                self._delay = self.backoff_s
            except asyncio.CancelledError:
                raise
            except HANGUP as exc:
                row.update(error_kind="client_hangup", close_code=None,
                           error=type(exc).__name__)
            except Exception as exc:  # noqa: BLE001
                code = error_code(exc)
                row.update(error_kind="vendor", close_code=code, error=type(exc).__name__)
                if code in LIMIT_CODES:
                    self.paused_until = self.clock() + self._delay
                    row["backoff_s"] = self._delay
                    self._delay = min(self._delay * 2, self.backoff_max_s)
            finally:
                self.inflight -= 1
                self.counts["done"] += 1
            self._log(row)

    def _log(self, row: dict) -> None:
        if self.log_path:
            with open(self.log_path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(row) + "\n")


def pipecat_synth(factory, idle_s: float = 0.8, max_s: float = 20.0):
    """Shadow synthesis through a Pipecat TTS service: its own small pipeline ending in a
    sink that drops the audio and keeps the time to first audio."""

    async def synth(text: str) -> dict:
        from pipecat.frames import frames as F  # noqa: N812
        from pipecat.pipeline.pipeline import Pipeline
        from pipecat.pipeline.runner import PipelineRunner
        from pipecat.pipeline.task import PipelineTask
        from pipecat.processors.frame_processor import FrameProcessor

        loop = asyncio.get_running_loop()
        got = {"first": None, "last": None, "bytes": 0, "error": None}

        class Sink(FrameProcessor):
            async def process_frame(self, frame, direction):
                await super().process_frame(frame, direction)
                if isinstance(frame, F.TTSAudioRawFrame):
                    now = loop.time()
                    got["first"] = got["first"] or now
                    got["last"], got["bytes"] = now, got["bytes"] + len(frame.audio)
                elif isinstance(frame, F.ErrorFrame):
                    got["error"] = frame
                await self.push_frame(frame, direction)

        task = PipelineTask(Pipeline([factory(), Sink()]), idle_timeout_secs=None,
                            cancel_on_idle_timeout=False, check_dangling_tasks=False,
                            enable_rtvi=False, enable_turn_tracking=False)
        runner = PipelineRunner(handle_sigint=False)
        await runner.add_workers(task)
        run = asyncio.create_task(runner.run())
        t0 = loop.time()
        for f in (F.LLMFullResponseStartFrame(), F.LLMTextFrame(text),
                  F.LLMFullResponseEndFrame()):
            await task.queue_frame(f)
        while loop.time() - t0 < max_s and not got["error"]:
            if got["last"] and loop.time() - got["last"] > idle_s:
                break
            await asyncio.sleep(0.05)
        await task.queue_frame(F.EndFrame())
        try:
            await asyncio.wait_for(run, timeout=5)
        except TimeoutError:
            await task.cancel()
        if got["error"] is not None:
            raise RuntimeError(str(getattr(got["error"], "error", got["error"]))[:200])
        return {"first_audio_ms": round((got["first"] - t0) * 1000, 1) if got["first"]
                else None, "audio_bytes": got["bytes"]}

    return synth


def ShadowTap(tee: ShadowTee, call_id: str):  # noqa: N802 - reads as a pipeline stage
    """A pass-through stage after the LLM: forwards every frame first, then offers the
    finished response text to the tee."""
    from pipecat.frames import frames as F  # noqa: N812
    from pipecat.processors.frame_processor import FrameProcessor

    class _Tap(FrameProcessor):
        def __init__(self):
            super().__init__()
            self.turn, self.buf = 0, []

        async def process_frame(self, frame, direction):
            await super().process_frame(frame, direction)
            await self.push_frame(frame, direction)
            if isinstance(frame, F.LLMFullResponseStartFrame):
                self.buf = []
            elif isinstance(frame, F.LLMTextFrame):
                self.buf.append(frame.text)
            elif isinstance(frame, F.LLMFullResponseEndFrame):
                self.turn += 1
                tee.offer(call_id, self.turn, "".join(self.buf))

    return _Tap()
