"""An 8 kHz phone-line filter for caller audio in simulation.

Band-pass 300 to 3400 Hz (two RBJ biquads), resample to 8 kHz, then a G.711 mu-law
round trip, so synthetic and recorded callers reach the agent as a phone line delivers
them. Pure Python; fast enough for clips of a few seconds.
"""

from __future__ import annotations

import bisect
import math
import struct

from ..export.audio import MULAW
from ..tts.render import resample

LINE_RATE = 8000


def _biquad(kind: str, f0: float, rate: int, q: float = 0.7071) -> tuple:
    w = 2 * math.pi * f0 / rate
    alpha, c = math.sin(w) / (2 * q), math.cos(w)
    lp = ((1 - c) / 2, 1 - c, (1 - c) / 2)
    hp = ((1 + c) / 2, -(1 + c), (1 + c) / 2)
    b = lp if kind == "lp" else hp
    a0, a1, a2 = 1 + alpha, -2 * c, 1 - alpha
    return tuple(x / a0 for x in b) + (a1 / a0, a2 / a0)


def _run(samples: list[float], coef: tuple) -> list[float]:
    b0, b1, b2, a1, a2 = coef
    x1 = x2 = y1 = y2 = 0.0
    out = []
    for x in samples:
        y = b0 * x + b1 * x1 + b2 * x2 - a1 * y1 - a2 * y2
        x2, x1, y2, y1 = x1, x, y1, y
        out.append(y)
    return out


_ULAW_VALUES = sorted(set(MULAW))


def _mulaw_round_trip(s: int) -> int:
    i = bisect.bisect_left(_ULAW_VALUES, s)
    cands = [_ULAW_VALUES[j] for j in (i - 1, i) if 0 <= j < len(_ULAW_VALUES)]
    return min(cands, key=lambda v: abs(v - s))


def line_filter(pcm16: bytes, rate: int) -> bytes:
    """PCM16 at any rate in; PCM16 at 8 kHz out, as a phone line would carry it."""
    n = len(pcm16) // 2
    if not n:
        return b""
    x = [float(v) for v in struct.unpack(f"<{n}h", pcm16[: n * 2])]
    for kind, f0 in (("hp", 300.0), ("hp", 300.0), ("lp", 3400.0), ("lp", 3400.0)):
        if f0 < rate / 2:
            x = _run(x, _biquad(kind, f0, rate))
    clipped = [max(-32768, min(32767, int(round(v)))) for v in x]
    pcm = resample(struct.pack(f"<{n}h", *clipped), rate, LINE_RATE)
    m = len(pcm) // 2
    return struct.pack(f"<{m}h", *(_mulaw_round_trip(v)
                                   for v in struct.unpack(f"<{m}h", pcm)))
