"""Build tests/fixtures/stt/golden: a tiny export with known answers.

Audio is tones, not speech: the replay adapter plays scripted finals, so the fixture
tests the runner, scoring and report with every number worked out by hand
(see ../golden_expected.yaml). Reference text is synthetic, written for the fixture.

    uv run python tests/fixtures/stt/make_golden.py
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
T0 = 1_765_000_000.0
RATE = 8000


def tone(duration: float, spans: list[tuple[float, float]], amp: int = 3000) -> bytes:
    n = int(duration * RATE)
    out = bytearray(n * 2)
    for a, b in spans:
        for i in range(int(a * RATE), min(n, int(b * RATE))):
            struct.pack_into("<h", out, i * 2, int(amp * math.sin(2 * math.pi * 300 * i / RATE)))
    return bytes(out)


def main() -> None:
    if HERE.exists():
        shutil.rmtree(HERE)
    export = HERE / "export"
    stt = {"stt_vendor": "deepgram", "stt_model": "nova-3"}
    tts = {"tts_vendor": "elevenlabs", "tts_model": "eleven_flash_v2_5", "tts_voice": "v1"}

    w = TurnWriter(export, "c-1001", call_started_at=T0)
    w.caller_turn(start=T0 + 0.5, end=T0 + 2.0, text="haan ji", **stt)
    w.agent_turn(start=T0 + 2.5, end=T0 + 5.0, text="आपकी EMI कितनी है?", **tts)
    w.caller_turn(start=T0 + 5.5, end=T0 + 9.0, text="EMI 125 hazaar hai", **stt)
    w.agent_turn(start=T0 + 9.2, end=T0 + 10.5, text="ठीक है।", **tts)
    w.caller_turn(start=T0 + 10.8, end=T0 + 11.6, text="nahi", **stt)
    write_wav(w.audio_path("caller"), tone(12.0, [(0.5, 2.0), (5.5, 9.0), (10.8, 11.6)]),
              RATE, "mulaw")

    w = TurnWriter(export, "c-1002", call_started_at=T0 + 100)
    w.caller_turn(start=T0 + 100.4, end=T0 + 103.0, text="mera account number hai", **stt)
    w.agent_turn(start=T0 + 103.5, end=T0 + 105.0, text="धन्यवाद।", **tts)
    w.caller_turn(start=T0 + 105.5, end=T0 + 108.0, text="I will pay by Friday", **stt)
    w.caller_turn(start=T0 + 108.5, end=T0 + 109.5, text="", **stt)
    write_wav(w.audio_path("caller"), tone(10.0, [(0.4, 3.0), (5.5, 8.0), (8.5, 9.5)]), RATE)

    # Mixed mono only: skipped for STT, with a warning from `pg export validate`.
    w = TurnWriter(export, "c-1003", call_started_at=T0 + 200)
    w.caller_turn(start=T0 + 200.5, end=T0 + 201.5, text="hello", **stt)
    write_wav(w.audio_path("mixed"), tone(3.0, [(0.5, 1.5)]), RATE)

    refs_dir = HERE / "refs"
    (refs_dir / "synthetic").mkdir(parents=True)
    write_wav(refs_dir / "synthetic" / "syn-0.wav", tone(2.5, [(0.2, 2.3)]), RATE)
    refs = [
        {"utterance_id": "c-1001:0", "text": "haan ji"},
        {"utterance_id": "c-1001:2", "text": "EMI ek lakh pachchis hazaar hai",
         "language": "mixed", "status": "fixed"},
        {"utterance_id": "c-1001:4", "text": "नहीं"},
        {"utterance_id": "c-1002:0", "text": "मेरा अकाउंट नंबर <unk> है", "status": "masked"},
        {"utterance_id": "c-1002:2", "text": "I will pay by Friday."},
        {"utterance_id": "c-1002:3", "text": "", "status": "dropped"},
        {"utterance_id": "syn:0", "text": "account number 98765 43210", "kind": "synthetic",
         "entities": ["9876543210"], "audio": "synthetic/syn-0.wav"},
    ]
    (refs_dir / "refs.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in refs), encoding="utf-8")
    (refs_dir / "refs.meta.json").write_text(json.dumps({
        "teachers": ["azure:mai-transcribe", "google:gemini"], "judge": "google:gemini",
        "excluded": ["murf:finch-indic (teacher; murf is tested in this run)"],
        "judge_gold_agreement": 0.961, "reduced": False, "pipeline_version": "fixture",
    }, indent=2))

    replay = HERE / "replay"
    replay.mkdir()
    scripts = {
        # Always right.
        "murf": [("c-1001", 2.18, "haan ji"), ("c-1001", 9.20, "EMI ₹1,25,000 hai"),
                 ("c-1001", 11.85, "नहीं"), ("c-1002", 3.25, "मेरा अकाउंट नंबर 1234 है"),
                 ("c-1002", 8.30, "I will pay by Friday"), ("c-1002", 9.80, "ok"),
                 ("syn-0000", 2.70, "account number 9876543210")],
        # Cuts c-1001:2 early (no word lost), romanizes one Hindi word, one substitution.
        "sarvam": [("c-1001", 2.30, "haan ji"), ("c-1001", 6.80, "EMI ek lakh"),
                   ("c-1001", 9.30, "pachchis hazaar hai"), ("c-1001", 11.90, "nahi"),
                   ("c-1002", 3.40, "मेरा अकाउंट नंबर है"),
                   ("c-1002", 8.50, "I will pay on Friday"),
                   ("syn-0000", 2.90, "account number 98765 43210")],
        # Misses c-1001:4, romanizes c-1002:0, drops half an account number, errors once.
        "deepgram": [("c-1001", 2.40, "han ji"), ("c-1001", 9.40, "EMI 125 hazaar hai"),
                     ("c-1002", 3.50, "mera account number 5 hai"),
                     ("c-1002", 8.60, "I will pay by Friday"),
                     ("syn-0000", 3.00, "account number 98765")],
    }
    # S7: Murf without its keyword hints mishears "EMI" once.
    scripts["murf.nohints"] = [(c, at, t.replace("EMI", "emmi")) for c, at, t in scripts["murf"]]
    for vendor, finals in scripts.items():
        lines = [{"call_id": c, "at": at, "text": t} for c, at, t in finals]
        if vendor == "deepgram":
            lines.append({"call_id": "c-1002", "at": 9.0, "error": "closed 1011", "code": 1011})
        (replay / f"{vendor}.jsonl").write_text(
            "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in lines), encoding="utf-8")

    (HERE / "proving-ground.toml").write_text('''# Golden fixture plan: three STT arms, no keys.
[agent]
name = "collections-hi-en"
customer = "Lending Co."
languages = ["hi", "en"]
entities = ["EMI"]
reference_teachers = ["azure:mai-transcribe", "google:gemini", "murf:finch-indic"]
reference_judge = "google:gemini"

[[candidates]]
arm = "stt"
vendor = "murf"
label = "Murf Finch-Indic"
service = "pipecat.services.murf.stt.FinchSTTService"
[candidates.args]
"params.model" = "finch-indic"
"params.keywords" = ["EMI"]

[[candidates]]
arm = "stt"
vendor = "sarvam"
label = "Sarvam Saaras v3"
service = "pipecat.services.sarvam.stt.SarvamSTTService"
[candidates.args]
model = "saaras:v3"

[[candidates]]
arm = "stt"
vendor = "deepgram"
role = "incumbent"
label = "Deepgram Nova-3"
service = "pipecat.services.deepgram.stt.DeepgramSTTService"
[candidates.args]
"live_options.model" = "nova-3"
''')


if __name__ == "__main__":
    main()
