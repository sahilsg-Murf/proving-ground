"""Audio filters run frame by frame, timed for added latency and CPU (N4)."""

from __future__ import annotations

import struct
import time
from dataclasses import dataclass, field


class NoFilter:
    key, label, runs_on, real = "none", "None (today)", "—", False

    async def start(self, sample_rate: int) -> None:
        pass

    async def filter(self, audio: bytes) -> bytes:
        return audio

    async def stop(self) -> None:
        pass


class GateFilter:
    """A deterministic noise gate: frames under the threshold become silence.

    Stands in for a real filter in replay runs and tests. It is not a product.
    """

    real = False

    def __init__(self, key: str, label: str, threshold: int = 1500, runs_on: str = "agent CPU"):
        self.key, self.label, self.threshold, self.runs_on = key, label, threshold, runs_on

    async def start(self, sample_rate: int) -> None:
        pass

    async def filter(self, audio: bytes) -> bytes:
        n = len(audio) // 2
        s = struct.unpack(f"<{n}h", audio[: n * 2])
        peak = max((abs(x) for x in s), default=0)
        return audio if peak >= self.threshold else b"\0" * len(audio)

    async def stop(self) -> None:
        pass


class PipecatFilter:
    """Wraps a pipecat BaseAudioFilter instance (Krisp, RNNoise, Koala, AIC...)."""

    real = True

    def __init__(self, key: str, label: str, instance, runs_on: str = "agent CPU"):
        self.key, self.label, self.instance, self.runs_on = key, label, instance, runs_on

    async def start(self, sample_rate: int) -> None:
        await self.instance.start(sample_rate)

    async def filter(self, audio: bytes) -> bytes:
        return await self.instance.filter(audio)

    async def stop(self) -> None:
        await self.instance.stop()


@dataclass
class FilterTiming:
    frame_ms: list[float] = field(default_factory=list)
    cpu_s: float = 0.0
    audio_s: float = 0.0

    @property
    def cpu_share(self) -> float | None:
        """Share of one core used per call (CPU seconds per audio second)."""
        return self.cpu_s / self.audio_s if self.audio_s else None


async def run_filter(flt, pcm16: bytes, sample_rate: int, timing: FilterTiming,
                     frame_s: float = 0.02) -> bytes:
    step = int(sample_rate * frame_s) * 2
    out = bytearray()
    await flt.start(sample_rate)
    try:
        for i in range(0, len(pcm16), step):
            chunk = pcm16[i:i + step]
            w0, c0 = time.perf_counter(), time.process_time()
            res = await flt.filter(chunk)
            timing.frame_ms.append((time.perf_counter() - w0) * 1000)
            timing.cpu_s += time.process_time() - c0
            out += res
    finally:
        await flt.stop()
    # Filters that buffer may return less than they were given; pad so turn times hold.
    out += b"\0" * max(0, len(pcm16) - len(out))
    timing.audio_s += len(pcm16) / 2 / sample_rate
    return bytes(out[: len(pcm16)])
