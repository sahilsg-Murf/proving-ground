"""Find the noisy calls: low speech-to-background ratio and sound in the caller channel
while the agent is talking (TV, a second voice, the street)."""

from __future__ import annotations

from dataclasses import asdict, dataclass

from ..export.audio import read_wav
from ..stt.runner import Job
from .dsp import FRAME_S, db, frame_rms


@dataclass
class NoiseProfile:
    call_id: str
    speech_db: float
    background_db: float
    snr_db: float
    active_in_agent_windows: float  # share of agent-talking frames with caller-channel sound
    score: float

    def to_json(self) -> dict:
        return asdict(self)


def _inside(t: float, spans: list[tuple[float, float]]) -> bool:
    return any(a <= t < b for a, b in spans)


def profile(job: Job, agent_spans: list[tuple[float, float]]) -> NoiseProfile:
    audio = read_wav(job.wav)
    levels = frame_rms(audio.pcm16, audio.sample_rate)
    speech = [(t.offset, t.end - t.call_started_at) for t in job.turns]
    sp, bg, agent = [], [], []
    for i, level in enumerate(levels):
        t = (i + 0.5) * FRAME_S
        if _inside(t, speech):
            sp.append(level)
        else:
            bg.append(level)
            if _inside(t, agent_spans):
                agent.append(level)
    speech_db = db(_median(sp)) if sp else 0.0
    background_db = db(_median(bg)) if bg else 0.0
    snr = speech_db - background_db
    floor = background_db if bg else 0.0
    active = (sum(1 for x in agent if db(x) >= max(40.0, floor + 6)) / len(agent)
              if agent else 0.0)
    return NoiseProfile(job.call_id, round(speech_db, 1), round(background_db, 1),
                        round(snr, 1), round(active, 3), round(-snr + 20 * active, 2))


def _median(values: list[float]) -> float:
    s = sorted(values)
    return s[len(s) // 2]


def noisiest(profiles: list[NoiseProfile], share: float = 0.2) -> list[NoiseProfile]:
    ranked = sorted(profiles, key=lambda p: (-p.score, p.call_id))
    return ranked[:max(1, round(len(ranked) * share))]
