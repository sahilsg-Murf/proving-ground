"""Render text through a streaming TTS and time it.

Tokens are sent at their logged pace (T3), so time to first audio is measured from the
first token the LLM produced, as on a live call. An optional interrupt is sent a set time
after the first audio, and the time until audio stops is measured (T5). Audio is converted
to the phone line's rate and encoding before anyone listens to it (T4).
"""

from __future__ import annotations

import asyncio
import contextlib
import struct
from dataclasses import dataclass, field

from ..redact import scrub
from ..stt.runner import classify_error


@dataclass
class Rendered:
    frames: list[tuple[float, bytes, int]] = field(default_factory=list)  # (t, pcm16, rate)
    first_token_t: float = 0.0
    interrupt_t: float | None = None
    error: str | None = None
    error_kind: str | None = None
    close_code: int | None = None

    @property
    def first_audio_ms(self) -> float | None:
        return round((self.frames[0][0] - self.first_token_t) * 1000, 1) if self.frames else None

    @property
    def stop_ms(self) -> float | None:
        if self.interrupt_t is None:
            return None
        after = [t for t, _, _ in self.frames if t > self.interrupt_t]
        return round(max(0.0, (max(after) - self.interrupt_t) * 1000), 1) if after else 0.0

    def pcm(self, rate: int) -> bytes:
        return b"".join(resample(p, r, rate) for _, p, r in self.frames)


def resample(pcm16: bytes, src: int, dst: int) -> bytes:
    if src == dst or not pcm16:
        return pcm16
    n = len(pcm16) // 2
    s = struct.unpack(f"<{n}h", pcm16[: n * 2])
    m = max(1, int(n * dst / src))
    out = []
    for i in range(m):
        x = i * src / dst
        j = int(x)
        frac = x - j
        a = s[min(j, n - 1)]
        b = s[min(j + 1, n - 1)]
        out.append(int(a + (b - a) * frac))
    return struct.pack(f"<{m}h", *out)


async def render(adapter, tokens: list[tuple[float, str]], sample_rate: int, speed: float = 1.0,
                 interrupt_after_s: float | None = None, max_s: float = 30.0) -> Rendered:
    loop = asyncio.get_running_loop()
    res = Rendered()
    t0 = loop.time()
    vclock = [0.0]

    def clock() -> float:
        return (loop.time() - t0) * speed if speed > 0 else vclock[0]

    first_audio = asyncio.Event()

    def emit(kind: str, pcm: bytes = b"", rate: int = 0, t: float | None = None,
             error: str | None = None, code: int | None = None) -> None:
        if kind == "audio" and pcm:
            res.frames.append((clock() if t is None else t, pcm, rate or sample_rate))
            first_audio.set()
        elif kind == "error" and res.error is None:
            res.error, res.error_kind, res.close_code = scrub(error or "error"), "vendor", code

    session = adapter.session(sample_rate)
    try:
        await session.start(emit)
        res.first_token_t = tokens[0][0] if tokens else 0.0
        for offset, text in tokens:
            if speed > 0:
                delay = t0 + offset / speed - loop.time()
                if delay > 0:
                    await asyncio.sleep(delay)
            vclock[0] = offset
            await session.text(text, offset)
        await session.end(clock())
        if interrupt_after_s is not None:
            if speed > 0:
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(first_audio.wait(), timeout=max_s / speed)
                if res.frames:
                    target = res.frames[0][0] + interrupt_after_s
                    await asyncio.sleep(max(0.0, (target - clock()) / speed))
                res.interrupt_t = clock()
            else:
                res.interrupt_t = session.first_audio_t() + interrupt_after_s
            await session.interrupt(res.interrupt_t)
        await session.close()
    except Exception as exc:  # noqa: BLE001 - recorded, never fatal
        kind, code = classify_error(exc)
        if res.error is None:
            res.error = scrub(f"{type(exc).__name__}: {str(exc)[:200]}")
            res.error_kind, res.close_code = kind, code
        with contextlib.suppress(Exception):
            await session.close()
    res.frames.sort(key=lambda f: f[0])
    return res
