"""Build tests/fixtures/bvc/golden: five calls, two noisy, with known answers.

Caller speech is a 6000-peak tone. Background is uniform noise (peak 20 to 150, under the
VAD threshold). Call n-4 also has 'TV' bursts (peak 1200) while the agent talks: an energy
VAD hears them, a noise gate removes them. Numbers are worked out in
../golden_expected.yaml.

    uv run python tests/fixtures/bvc/make_golden.py
"""

from __future__ import annotations

import json
import math
import shutil
import struct
from pathlib import Path

from proving_ground.export.audio import write_wav
from proving_ground.export.writer import TurnWriter

HERE = Path(__file__).resolve().parent / "golden"
T0 = 1_765_100_000.0
RATE = 8000
CALLER = [(1.0, 2.5), (7.0, 8.5)]
AGENT = [(3.0, 6.5), (9.0, 11.5)]


def audio(noise_peak: int, bursts: list[tuple[float, float]], seed: int) -> bytes:
    n = 12 * RATE
    x = seed
    out = bytearray(n * 2)
    for i in range(n):
        x = (1103515245 * x + 12345) % 2**31
        v = int((x / 2**31 * 2 - 1) * noise_peak)
        t = i / RATE
        if any(a <= t < b for a, b in CALLER):
            v += int(6000 * math.sin(2 * math.pi * 300 * t))
        if any(a <= t < b for a, b in bursts):
            v += int(1200 * math.sin(2 * math.pi * 450 * t))
        struct.pack_into("<h", out, i * 2, max(-32768, min(32767, v)))
    return bytes(out)


CALLS = {"n-1": (20, []), "n-2": (30, []), "n-3": (150, []),
         "n-4": (150, [(4.0, 4.6), (10.0, 10.6)]), "n-5": (40, [(4.0, 4.6)])}
REFS = {"n-3:0": "mera emi kitna hai", "n-3:2": "kal tak payment kar dunga",
        "n-4:0": "haan main sun raha hoon", "n-4:2": "account number bataiye"}
# (stt vendor, filter) -> [(call, at, text)]. Caller turns end at 2.5 s and 8.5 s.
SCRIPTS = {
    ("murf", "none"): [("n-3", 2.7, "mera emi kitni hai"), ("n-3", 8.7, "kal tak payment kar dunga"),
                       ("n-4", 2.7, "haan main sun rahe hoon"), ("n-4", 8.7, "account number")],
    ("murf", "krisp"): [("n-3", 2.72, "mera emi kitna hai"), ("n-3", 8.72, "kal tak payment kar dunga"),
                        ("n-4", 2.72, "haan main sun rahe hoon"),
                        ("n-4", 8.72, "account number bataiye")],
    ("murf", "murf"): [("n-3", 2.81, "mera emi kitna hai"), ("n-3", 8.81, "kal tak payment kar dunga"),
                       ("n-4", 2.81, "haan main sun raha hoon"),
                       ("n-4", 8.81, "account number bataiye")],
    ("deepgram", "none"): [("n-3", 2.8, "mera emi kitne he"), ("n-3", 8.8, "kal tak payment car dunga"),
                           ("n-4", 1.8, "haan main"), ("n-4", 2.75, "sun raha hoon"),
                           ("n-4", 8.8, "account number batayiye")],
    ("deepgram", "krisp"): [("n-3", 2.8, "mera emi kitne hai"), ("n-3", 8.8, "kal tak payment kar dunga"),
                            ("n-4", 2.8, "haan main sun raha hoon"),
                            ("n-4", 8.8, "account number batayiye")],
}


def main() -> None:
    if HERE.exists():
        shutil.rmtree(HERE)
    export = HERE / "export"
    for k, (call, (peak, bursts)) in enumerate(CALLS.items()):
        w = TurnWriter(export, call, call_started_at=T0 + 100 * k)
        start = w.call_started_at
        for (ca, cb), (aa, ab) in zip(CALLER, AGENT, strict=True):
            w.caller_turn(start=start + ca, end=start + cb, stt_vendor="deepgram",
                          stt_model="nova-3")
            w.agent_turn(start=start + aa, end=start + ab, text="ji", tts_vendor="elevenlabs")
        write_wav(w.audio_path("caller"), audio(peak, bursts, seed=k + 1), RATE)
    refs = HERE / "refs"
    refs.mkdir()
    (refs / "refs.jsonl").write_text("".join(
        json.dumps({"utterance_id": u, "text": t}) + "\n" for u, t in REFS.items()))
    (refs / "refs.meta.json").write_text(json.dumps(
        {"teachers": ["azure:mai-transcribe", "google:gemini"], "judge": "google:gemini"}))
    replay = HERE / "replay"
    replay.mkdir()
    for (vendor, flt), finals in SCRIPTS.items():
        (replay / f"{vendor}.{flt}.jsonl").write_text("".join(
            json.dumps({"call_id": c, "at": at, "text": t}) + "\n" for c, at, t in finals))
    (HERE / "proving-ground.toml").write_text('''[agent]
name = "collections-hi-en"
customer = "Lending Co."
diarization = false
frontend_noise_cancellation = false

[[candidates]]
arm = "stt"
vendor = "murf"
label = "Murf Finch-Indic"
service = "pipecat.services.murf.stt.FinchSTTService"
[candidates.args]
"params.model" = "finch-indic"

[[candidates]]
arm = "stt"
vendor = "deepgram"
role = "incumbent"
label = "Deepgram Nova-3"
service = "pipecat.services.deepgram.stt.DeepgramSTTService"
[candidates.args]
"live_options.model" = "nova-3"

[[candidates]]
arm = "bvc"
vendor = "krisp"
label = "Krisp BVC Telephony"
service = "pipecat.audio.filters.krisp_viva_filter.KrispVivaFilter"
''')


if __name__ == "__main__":
    main()
