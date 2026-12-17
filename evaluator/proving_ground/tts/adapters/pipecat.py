"""Run a Pipecat TTS service as the agent builds it: LLM text frames in, audio out."""

from __future__ import annotations

import asyncio

from ...redact import Secret


class _Session:
    def __init__(self, adapter: PipecatTTSAdapter, rate: int):
        self.adapter, self.rate = adapter, rate
        self.task = self.runner_task = self.F = None
        self.started = False
        self.last_audio = None
        self._first = None

    async def start(self, emit) -> None:
        from pipecat.frames import frames as F  # noqa: N812
        from pipecat.pipeline.pipeline import Pipeline
        from pipecat.pipeline.runner import PipelineRunner
        from pipecat.pipeline.task import PipelineParams, PipelineTask
        from pipecat.processors.frame_processor import FrameProcessor

        self.F = F
        session = self
        loop = asyncio.get_running_loop()

        class Sink(FrameProcessor):
            async def process_frame(self, frame, direction):
                await super().process_frame(frame, direction)
                if isinstance(frame, F.TTSAudioRawFrame):
                    session.last_audio = loop.time()
                    if session._first is None:
                        session._first = loop.time()
                    emit("audio", frame.audio, frame.sample_rate)
                elif isinstance(frame, F.ErrorFrame):
                    emit("error", error=str(getattr(frame, "error", frame))[:200])
                await self.push_frame(frame, direction)

        service = self.adapter.factory(self.rate)
        self.task = PipelineTask(
            Pipeline([service, Sink()]),
            params=PipelineParams(audio_out_sample_rate=self.rate),
            idle_timeout_secs=None, cancel_on_idle_timeout=False, check_dangling_tasks=False,
            enable_rtvi=False, enable_turn_tracking=False)
        runner = PipelineRunner(handle_sigint=False)
        await runner.add_workers(self.task)
        self.runner_task = asyncio.create_task(runner.run())
        await asyncio.sleep(0)

    async def text(self, token: str, t: float) -> None:
        if not self.started:
            self.started = True
            await self.task.queue_frame(self.F.LLMFullResponseStartFrame())
        await self.task.queue_frame(self.F.LLMTextFrame(token))

    async def end(self, t: float) -> None:
        await self.task.queue_frame(self.F.LLMFullResponseEndFrame())

    def first_audio_t(self) -> float:
        return 0.0

    async def interrupt(self, t: float) -> None:
        await self.task.queue_frame(self.F.InterruptionFrame())

    async def close(self) -> None:
        if self.task is None:
            return
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self.adapter.max_s
        # Done once audio has been quiet for idle_s, or at the deadline if none ever came.
        while loop.time() < deadline and not self.runner_task.done():
            if self.last_audio is not None and loop.time() - self.last_audio > self.adapter.idle_s:
                break
            await asyncio.sleep(0.05)
        if not self.runner_task.done():
            await self.task.queue_frame(self.F.EndFrame())
            try:
                await asyncio.wait_for(self.runner_task, timeout=10)
            except TimeoutError:
                await self.task.cancel()


class PipecatTTSAdapter:
    real_time = True

    def __init__(self, service_cls: type, kwargs: dict, label: str, vendor: str,
                 api_key: Secret | None = None, idle_s: float = 1.5, max_s: float = 30.0):
        self.service_cls, self.kwargs, self.label, self.vendor = service_cls, kwargs, label, vendor
        self._api_key = api_key
        self.idle_s, self.max_s = idle_s, max_s

    def factory(self, sample_rate: int):
        kwargs = dict(self.kwargs)
        kwargs.setdefault("sample_rate", sample_rate)
        if self._api_key is not None:
            kwargs["api_key"] = self._api_key.reveal()
        return self.service_cls(**kwargs)

    def session(self, sample_rate: int) -> _Session:
        return _Session(self, sample_rate)

    def __repr__(self) -> str:
        return f"PipecatTTSAdapter({self.label!r})"
