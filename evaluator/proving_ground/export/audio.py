"""Read export WAV files with the standard library.

Handles PCM16, mu-law and a-law (G.711) WAVs, mono. Everything is decoded to 16-bit
little-endian PCM at the file's own rate: the runner never resamples, so a vendor hears
the line as callers do.
"""

from __future__ import annotations

import bisect
import struct
from dataclasses import dataclass
from pathlib import Path

FORMAT_PCM, FORMAT_ALAW, FORMAT_MULAW = 1, 6, 7


class AudioError(ValueError):
    pass


def _mulaw_table() -> list[int]:
    out = []
    for byte in range(256):
        u = ~byte & 0xFF
        sign, exponent, mantissa = u & 0x80, (u >> 4) & 0x07, u & 0x0F
        sample = ((mantissa << 3) + 0x84) << exponent
        sample -= 0x84
        out.append(-sample if sign else sample)
    return out


def _alaw_table() -> list[int]:
    out = []
    for byte in range(256):
        a = byte ^ 0x55
        sign, exponent, mantissa = a & 0x80, (a >> 4) & 0x07, a & 0x0F
        sample = ((mantissa << 4) + 8 if exponent == 0
                  else ((mantissa << 4) + 0x108) << (exponent - 1))
        out.append(sample if sign else -sample)
    return out


MULAW = _mulaw_table()
ALAW = _alaw_table()


@dataclass
class Audio:
    pcm16: bytes  # little-endian signed 16-bit mono
    sample_rate: int
    source_encoding: str  # pcm | mulaw | alaw

    @property
    def duration(self) -> float:
        return len(self.pcm16) / 2 / self.sample_rate

    def slice(self, start_s: float, end_s: float) -> bytes:
        a = max(0, int(start_s * self.sample_rate)) * 2
        b = max(a, int(end_s * self.sample_rate)) * 2
        return self.pcm16[a:b]

    def rms(self, start_s: float, end_s: float) -> float:
        data = self.slice(start_s, end_s)
        n = len(data) // 2
        if not n:
            return 0.0
        samples = struct.unpack(f"<{n}h", data[: n * 2])
        return (sum(s * s for s in samples) / n) ** 0.5


def read_wav(path: Path) -> Audio:
    raw = Path(path).read_bytes()
    if raw[:4] != b"RIFF" or raw[8:12] != b"WAVE":
        raise AudioError(f"{path}: not a RIFF/WAVE file")
    pos, fmt, data = 12, None, None
    while pos + 8 <= len(raw):
        cid, size = raw[pos:pos + 4], struct.unpack("<I", raw[pos + 4:pos + 8])[0]
        body = raw[pos + 8:pos + 8 + size]
        if cid == b"fmt ":
            fmt = struct.unpack("<HHIIHH", body[:16])
        elif cid == b"data":
            data = body
        pos += 8 + size + (size & 1)
    if fmt is None or data is None:
        raise AudioError(f"{path}: missing fmt or data chunk")
    tag, channels, rate, _, _, bits = fmt
    if tag == 0xFFFE:  # WAVE_FORMAT_EXTENSIBLE: treat as PCM if 16-bit
        tag = FORMAT_PCM
    if channels != 1:
        raise AudioError(f"{path}: {channels} channels; the export needs one mono file per side")
    if tag == FORMAT_PCM and bits == 16:
        return Audio(bytes(data[: len(data) // 2 * 2]), rate, "pcm")
    if tag in (FORMAT_MULAW, FORMAT_ALAW) and bits == 8:
        table = MULAW if tag == FORMAT_MULAW else ALAW
        pcm = struct.pack(f"<{len(data)}h", *(table[b] for b in data))
        return Audio(pcm, rate, "mulaw" if tag == FORMAT_MULAW else "alaw")
    raise AudioError(f"{path}: unsupported format tag {tag} with {bits} bits")


def write_wav(path: Path, pcm16: bytes, sample_rate: int, encoding: str = "pcm") -> None:
    """Write mono PCM16, or encode to mu-law/a-law (used by fixtures and synthetic clips)."""
    if encoding == "pcm":
        tag, bits, payload = FORMAT_PCM, 16, pcm16
    else:
        table = MULAW if encoding == "mulaw" else ALAW
        lookup = {}
        for code, value in enumerate(table):
            lookup.setdefault(value, code)
        values = sorted(lookup)
        n = len(pcm16) // 2
        out = bytearray()
        for s in struct.unpack(f"<{n}h", pcm16[: n * 2]):
            i = bisect.bisect_left(values, s)
            cands = [v for v in (values[i - 1] if i else None,
                                 values[i] if i < len(values) else None) if v is not None]
            out.append(lookup[min(cands, key=lambda v: abs(v - s))])
        tag = FORMAT_MULAW if encoding == "mulaw" else FORMAT_ALAW
        bits, payload = 8, bytes(out)
    block = bits // 8
    fmt = struct.pack("<HHIIHH", tag, 1, sample_rate, sample_rate * block, block, bits)
    body = b"WAVE" + b"fmt " + struct.pack("<I", len(fmt)) + fmt
    body += b"data" + struct.pack("<I", len(payload)) + payload + (b"\0" if len(payload) & 1
                                                                   else b"")
    Path(path).write_bytes(b"RIFF" + struct.pack("<I", len(body)) + body)
