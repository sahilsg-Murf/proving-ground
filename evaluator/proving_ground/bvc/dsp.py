"""Small signal helpers in pure Python: frame energies, an energy VAD, delay estimate."""

from __future__ import annotations

import math
import struct
from dataclasses import dataclass

FRAME_S = 0.02


def samples(pcm16: bytes) -> tuple[int, ...]:
    n = len(pcm16) // 2
    return struct.unpack(f"<{n}h", pcm16[: n * 2])


def frame_rms(pcm16: bytes, sample_rate: int, frame_s: float = FRAME_S) -> list[float]:
    s = samples(pcm16)
    step = max(1, int(sample_rate * frame_s))
    out = []
    for i in range(0, len(s) - step + 1, step):
        chunk = s[i:i + step]
        out.append(math.sqrt(sum(x * x for x in chunk) / step))
    return out


def db(value: float) -> float:
    return 20 * math.log10(max(value, 1.0))


@dataclass
class VadParams:
    threshold_db: float = 42.0  # absolute level that counts as voice (16-bit full scale ~90 dB)
    start_s: float = 0.2  # voiced time before a start is declared (Pipecat's default)
    stop_s: float = 0.8  # silence before a stop is declared


def vad_starts(levels: list[float], params: VadParams | None = None,
               frame_s: float = FRAME_S) -> list[float]:
    """Times (s) at which an energy VAD declares 'user started speaking'."""
    p = params or VadParams()
    need_on, need_off = round(p.start_s / frame_s), round(p.stop_s / frame_s)
    starts, speaking, on, off = [], False, 0, 0
    for i, level in enumerate(levels):
        voiced = db(level) >= p.threshold_db
        if not speaking:
            on = on + 1 if voiced else 0
            if on >= need_on:
                speaking, off = True, 0
                starts.append(round((i + 1) * frame_s, 3))
        else:
            off = 0 if voiced else off + 1
            if off >= need_off:
                speaking, on = False, 0
    return starts


def estimate_delay_s(before: list[float], after: list[float], max_lag_frames: int = 25,
                     frame_s: float = 0.005) -> float:
    """Lag of 'after' behind 'before' by envelope cross-correlation (filter buffering)."""
    if not before or not after:
        return 0.0
    mb = sum(before) / len(before)
    ma = sum(after) / len(after)
    b = [x - mb for x in before]
    a = [x - ma for x in after]
    best, best_lag = -math.inf, 0
    for lag in range(0, max_lag_frames + 1):
        n = min(len(b), len(a) - lag)
        if n <= 0:
            break
        score = sum(b[i] * a[i + lag] for i in range(n)) / n
        if score > best:
            best, best_lag = score, lag
    return best_lag * frame_s
