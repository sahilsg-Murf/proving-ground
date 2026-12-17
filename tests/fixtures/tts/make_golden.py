"""Build tests/fixtures/tts/golden: a tiny Stage 4 fixture with known answers.

Agent text is synthetic, written for the fixture. The replay TTS plays tones with
scripted latencies, and the replay judge gives scripted verdicts, so every number in the
report is worked out by hand in ../golden_expected.yaml.

    uv run python tests/fixtures/tts/make_golden.py
"""

from __future__ import annotations

import json
import math
import shutil
import struct
from pathlib import Path

from proving_ground.export.audio import write_wav
from proving_ground.export.writer import TurnWriter
from proving_ground.tts.terms import fixed_items, mine_terms, turn_items, write_items

HERE = Path(__file__).resolve().parent / "golden"
T0 = 1_766_000_000.0
RATE = 8000
TTS = {"tts_vendor": "cartesia", "tts_model": "sonic-2", "tts_voice": "v1"}
STT = {"stt_vendor": "deepgram", "stt_model": "nova-3"}

# Agent turns: (call, start offset, text, token offsets from the first token).
TURNS = [
    ("c-2001", 2.0, ["आपकी ", "EMI ", "₹12,500 ", "है।"], [0.0, 0.12, 0.30, 0.41]),
    ("c-2001", 6.0, ["Namaste ", "Ravindranath ", "ji, ", "aapka ", "payment ", "5 ", "March ",
                     "tak ", "ho ", "jayega."], [0.0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8,
                                                0.9]),
    ("c-2002", 2.0, ["Your ", "EMI ", "of ", "₹12,500 ", "is ", "due ", "on ", "10 ", "March."],
     [0.0, 0.08, 0.16, 0.24, 0.32, 0.40, 0.48, 0.56, 0.64]),
    ("c-2002", 6.0, ["Namaste ", "Ravindranath ", "ji, ", "kya ", "aap ", "UPI ", "se ", "pay ",
                     "karenge?"], [0.0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8]),
    ("c-2002", 10.0, ["Thank ", "you ", "for ", "calling ", "Lending ", "Co."],
     [0.0, 0.1, 0.2, 0.3, 0.4, 0.5]),
]


def tone(seconds: float) -> bytes:
    n = int(seconds * RATE)
    return struct.pack(f"<{n}h", *(int(2000 * math.sin(2 * math.pi * 220 * i / RATE))
                                   for i in range(n)))


def main() -> None:
    if HERE.exists():
        shutil.rmtree(HERE)
    export = HERE / "export"
    texts = []
    for call in ("c-2001", "c-2002"):
        base = T0 if call == "c-2001" else T0 + 100
        w = TurnWriter(export, call, call_started_at=base)
        for c, start, toks, offs in TURNS:
            if c != call:
                continue
            text = "".join(toks).strip()
            texts.append(text)
            w.caller_turn(start=base + start - 1.5, end=base + start - 0.5, text="haan", **STT)
            llm = [[round(base + start - 0.8 + o, 3), t] for t, o in zip(toks, offs, strict=True)]
            w.agent_turn(start=base + start, end=base + start + 2.5, text=text,
                         extra={"llm_tokens": llm}, **TTS)
        write_wav(w.audio_path("caller"), tone(1.0), RATE, "mulaw")

    from proving_ground.export.schema import load_turns

    turns = load_turns(export)
    items = mine_terms(texts) + fixed_items(["devanagari"]) + turn_items(turns)
    write_items(HERE / "items.jsonl", items)
    by_text = {i.text: i for i in items if i.kind == "fixed"}

    (HERE / "proving-ground.toml").write_text('''# Golden Stage 4 plan: three TTS arms, no keys.
[agent]
name = "collections-hi-en"
customer = "Lending Co."
line = "mulaw/8000"

[[candidates]]
arm = "tts"
vendor = "murf"
label = "Murf Falcon"
service = "pipecat.services.murf.MurfTTSService"
[candidates.args]
model = "falcon-2.1"
voice_id = "hi-IN-ayushi"

[[candidates]]
arm = "tts"
vendor = "cartesia"
role = "incumbent"
label = "Cartesia Sonic-2"
service = "pipecat.services.cartesia.CartesiaTTSService"
[candidates.args]
model = "sonic-2"
voice_id = "v1"

[[candidates]]
arm = "tts"
vendor = "elevenlabs"
label = "ElevenLabs Flash v2.5"
service = "pipecat.services.elevenlabs.ElevenLabsTTSService"
[candidates.args]
model = "eleven_flash_v2_5"
voice_id = "v2"
''', encoding="utf-8")

    t = texts
    replay = HERE / "replay"
    replay.mkdir()
    scripts = {
        "murf": {"first_audio_ms": 200, "stop_ms": 70, "chars_per_s": 15,
                 "first_audio_by_text": {t[0]: 180, t[2]: 240},
                 "errors": {by_text["शुल्क ₹999.50 है।"].text:
                            {"error": "Broken pipe", "kind": "client_hangup"}}},
        "cartesia": {"first_audio_ms": 300, "stop_ms": 150, "chars_per_s": 15,
                     "first_audio_by_text": {t[4]: 260}},
        "elevenlabs": {"first_audio_ms": [250], "stop_ms": 110, "chars_per_s": 15,
                       "first_audio_by_text": {t[1]: 400, t[3]: 330},
                       "errors": {by_text["आखिरी तारीख 31/12/2025 है।"].text:
                                  {"error": "close 1011 internal error", "code": 1011}}},
    }
    for vendor, s in scripts.items():
        (replay / f"{vendor}.json").write_text(json.dumps(s, ensure_ascii=False, indent=1),
                                              encoding="utf-8")

    ids = {i.term if i.kind != "turn" else i.text: i.id for i in items}
    fx = {i.text: i.id for i in items if i.kind == "fixed"}

    def err(kind, words, note):
        return {"error": True, "type": kind, "words": words, "note": note}

    clean = {"error": False, "type": None, "words": [], "note": ""}
    judge = [
        {"key": f"murf|{ids['Ravindranath']}",
         "responses": [err("mispronunciation", ["Ravindranath"], "stress on the wrong syllable")]},
        {"key": f"cartesia|{ids['EMI']}",
         "responses": [err("mispronunciation", ["EMI"], "read as the word 'emmy'")]},
        {"key": f"cartesia|{ids['₹12,500']}",
         "responses": [err("number_reading", ["₹12,500"], "read as one two five zero zero")]},
        {"key": f"cartesia|{fx['आपकी EMI ₹1,25,000 है।']}",
         "responses": [err("number_reading", ["₹1,25,000"], "read as one twenty-five thousand")]},
        {"key": f"cartesia|{fx['लोन की राशि ₹1,00,00,000 है।']}",
         "responses": [err("number_reading", ["₹1,00,00,000"], "read as ten million")]},
        {"key": f"cartesia|{ids[t[3]]}",
         "responses": [err("skipped_or_added", ["ji"], "'ji' left out")]},
        # Disagrees with itself: error, clean, error -> majority error, not unanimous.
        {"key": f"elevenlabs|{ids['UPI']}",
         "responses": [err("mispronunciation", ["UPI"], "read as 'oopy'"), clean,
                       err("mispronunciation", ["UPI"], "read as 'oopy'")]},
        # One malformed answer, retried, then valid.
        {"key": f"elevenlabs|{fx['अगली किस्त 15 मार्च 2026 को है।']}",
         "responses": [{"error": "yes"}, err("number_reading", ["15 मार्च 2026"],
                                             "year read as two zero two six"),
                       err("number_reading", ["15 मार्च 2026"], "year read digit by digit"),
                       err("number_reading", ["15 मार्च 2026"], "year read digit by digit")]},
    ]
    (HERE / "judge.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n"
                                              for r in judge), encoding="utf-8")

    # Gold set for calibration: 5 clips with a known error, 5 without. The replay judge
    # catches 4 of the 5 errors and flags 1 clean clip: precision 4/5, recall 4/5.
    gold_dir = HERE / "gold"
    (gold_dir / "clips").mkdir(parents=True)
    gold, gold_judge = [], []
    for k in range(10):
        clip = f"clips/g-{k:02d}.wav"
        write_wav(gold_dir / clip, tone(0.5), RATE, "mulaw")
        has_error = k < 5
        gold.append({"clip": clip, "text": f"Gold sentence {k}.", "error": has_error})
        flagged = (has_error and k != 4) or k == 9
        if flagged:
            gold_judge.append({"key": clip, "responses": [err("mispronunciation", ["Gold"],
                                                              "gold")]})
    (gold_dir / "gold.meta.json").write_text(json.dumps({
        "name": "Murf's Hindi and code-mixed gold set", "maintainer": "Murf"}))
    (gold_dir / "gold.jsonl").write_text("".join(json.dumps(r) + "\n" for r in gold))
    (gold_dir / "judge.jsonl").write_text("".join(json.dumps(r) + "\n" for r in gold_judge))


if __name__ == "__main__":
    main()
