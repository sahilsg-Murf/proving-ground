"""Run a Pipecat STT service exactly as the agent builds it.

Each call gets a fresh service and pipeline: the service, then a sink that records
transcription frames. The runner feeds InputAudioRawFrames at recorded speed and VAD
frames at the export's turn boundaries, so services that finalise on VAD stop do so.
Pipecat is optional: ``pip install "proving-ground[pipecat]"`` plus the vendor's extra.
"""

from __future__ import annotations

import asyncio
import importlib

from ...redact import Secret


def import_object(path: str, owner: type | None = None):
    """'pkg.mod.Class', or '.Inner' for an attribute of ``owner``."""
    if path.startswith("."):
        if owner is None:
            raise ValueError(f"{path}: a relative name needs the service class")
        obj = owner
        for part in path[1:].split("."):
            obj = getattr(obj, part)
        return obj
    module, _, name = path.rpartition(".")
    return getattr(importlib.import_module(module), name)


def build_kwargs(args: dict, nested: dict, service_cls: type | None = None) -> dict:
    """Turn plan args with dotted keys into constructor kwargs.

    ``{"params.model": "x", "sample_rate": 8000}`` with ``nested={"params": ".InputParams"}``
    becomes ``{"params": Service.InputParams(model="x"), "sample_rate": 8000}``.
    """
    flat: dict = {}
    groups: dict[str, dict] = {}
    for key, value in args.items():
        head, dot, rest = key.partition(".")
        if dot:
            groups.setdefault(head, {})[rest] = value
        else:
            flat[key] = value
    for head, values in groups.items():
        target = nested.get(head)
        if target is None:
            raise ValueError(f"no class known for '{head}.*' arguments; add it under "
                             f"nested_classes in the binding")
        flat[head] = import_object(target, service_cls)(**values)
    return flat


class _Session:
    def __init__(self, adapter: PipecatAdapter, sample_rate: int):
        self.adapter = adapter
        self.sample_rate = sample_rate
        self.task = None
        self.runner_task = None
        self.frames = None

    async def start(self, emit) -> None:
        from pipecat.frames import frames as F  # noqa: N812
        from pipecat.pipeline.pipeline import Pipeline
        from pipecat.pipeline.runner import PipelineRunner
        from pipecat.pipeline.task import PipelineParams, PipelineTask
        from pipecat.processors.frame_processor import FrameProcessor

        self.frames = F

        class Sink(FrameProcessor):
            async def process_frame(self, frame, direction):
                await super().process_frame(frame, direction)
                if isinstance(frame, F.TranscriptionFrame):
                    emit("final", frame.text)
                elif isinstance(frame, F.InterimTranscriptionFrame):
                    emit("interim", frame.text)
                elif isinstance(frame, F.ErrorFrame):
                    emit("error", error=str(getattr(frame, "error", frame))[:200])
                await self.push_frame(frame, direction)

        service = self.adapter.factory(self.sample_rate)
        self.task = PipelineTask(
            Pipeline([service, Sink()]),
            params=PipelineParams(audio_in_sample_rate=self.sample_rate),
            idle_timeout_secs=None, cancel_on_idle_timeout=False, check_dangling_tasks=False,
            enable_rtvi=False, enable_turn_tracking=False,
        )
        runner = PipelineRunner(handle_sigint=False)
        if hasattr(runner, "add_workers"):  # Pipecat >= 1.3
            await runner.add_workers(self.task)
            self.runner_task = asyncio.create_task(runner.run())
        else:
            self.runner_task = asyncio.create_task(runner.run(self.task))
        await asyncio.sleep(0)

    async def audio(self, chunk: bytes, t: float) -> None:
        if self.runner_task.done():
            exc = self.runner_task.exception()
            raise exc or ConnectionError("pipeline stopped")
        await self.task.queue_frame(self.frames.InputAudioRawFrame(chunk, self.sample_rate, 1))

    async def speech(self, started: bool, t: float) -> None:
        F = self.frames  # noqa: N806
        await self.task.queue_frame(F.VADUserStartedSpeakingFrame() if started
                                    else F.VADUserStoppedSpeakingFrame())

    async def close(self) -> None:
        if self.task is None:
            return
        if not self.runner_task.done():
            await self.task.queue_frame(self.frames.EndFrame())
            try:
                await asyncio.wait_for(self.runner_task, timeout=self.adapter.close_timeout)
            except TimeoutError:
                await self.task.cancel()


class PipecatAdapter:
    real_time = True

    def __init__(self, service_cls: type, kwargs: dict, label: str, vendor: str,
                 api_key: Secret | None = None, close_timeout: float = 10.0):
        self.service_cls = service_cls
        self.kwargs = kwargs
        self.label = label
        self.vendor = vendor
        self._api_key = api_key
        self.close_timeout = close_timeout

    def factory(self, sample_rate: int):
        kwargs = dict(self.kwargs)
        kwargs.setdefault("sample_rate", sample_rate)
        if self._api_key is not None:
            kwargs["api_key"] = self._api_key.reveal()
        return self.service_cls(**kwargs)

    def session(self, call_id: str, sample_rate: int) -> _Session:
        return _Session(self, sample_rate)

    def __repr__(self) -> str:  # never shows kwargs or the key
        return f"PipecatAdapter({self.label!r})"
