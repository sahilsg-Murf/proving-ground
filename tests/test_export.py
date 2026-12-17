import json
import math
import struct

import pytest

from proving_ground.export import load_turns, validate_export
from proving_ground.export.audio import AudioError, read_wav, write_wav
from proving_ground.export.schema import SCHEMA_VERSION, Turn, parse_ts
from proving_ground.export.writer import TurnWriter

T0 = 1_765_000_000.0


def sine(seconds=0.5, rate=8000, amp=8000):
    n = int(seconds * rate)
    return struct.pack(f"<{n}h", *(int(amp * math.sin(2 * math.pi * 440 * i / rate))
                                   for i in range(n)))


def test_timestamps():
    assert parse_ts("2025-12-06T05:46:40+00:00") == T0
    assert parse_ts("2025-12-06T05:46:40Z") == T0
    assert parse_ts(T0) == T0
    with pytest.raises(ValueError, match="offset"):
        parse_ts("2025-12-06T05:46:40")


def test_writer_round_trip(tmp_path):
    w = TurnWriter(tmp_path, "c-1", call_started_at=T0)
    w.caller_turn(start=T0 + 1, end=T0 + 2.5, text="haan ji", stt_vendor="deepgram",
                  stt_final_at=T0 + 2.7, language="hi")
    w.agent_turn(start=T0 + 3, end=T0 + 4, text="ठीक है", tts_vendor="elevenlabs",
                 tts_voice="v1")
    lines = (tmp_path / "turns.jsonl").read_text(encoding="utf-8").splitlines()
    assert json.loads(lines[0])["schema"] == SCHEMA_VERSION
    turns = load_turns(tmp_path)
    assert [t.turn_index for t in turns] == [0, 1]
    assert turns[0].offset == pytest.approx(1.0)
    assert turns[0].utterance_id == "c-1:0"
    assert turns[0].stt_final_at == pytest.approx(T0 + 2.7)
    assert turns[1].text == "ठीक है"
    assert Turn.from_json(turns[1].to_json()) == turns[1]


@pytest.mark.parametrize("encoding", ["pcm", "mulaw", "alaw"])
def test_wav_round_trip(tmp_path, encoding):
    pcm = sine()
    write_wav(tmp_path / "a.wav", pcm, 8000, encoding)
    audio = read_wav(tmp_path / "a.wav")
    assert audio.sample_rate == 8000 and audio.source_encoding == encoding
    assert audio.duration == pytest.approx(0.5)
    a = struct.unpack(f"<{len(pcm) // 2}h", pcm)
    b = struct.unpack(f"<{len(audio.pcm16) // 2}h", audio.pcm16)
    worst = max(abs(x - y) for x, y in zip(a, b, strict=True))
    assert worst == 0 if encoding == "pcm" else worst < 400  # G.711 step at this level


def test_g711_tables_match_reference_points():
    from proving_ground.export.audio import ALAW, MULAW
    # ITU-T G.711: mu-law 0xFF and a-law 0xD5 are the smallest positive steps.
    assert MULAW[0xFF] == 0 and MULAW[0x00] == -32124 and MULAW[0x80] == 32124
    assert ALAW[0xD5] == 8 and ALAW[0x55] == -8 and ALAW[0xAA] == 32256


def test_stereo_is_refused(tmp_path):
    path = tmp_path / "s.wav"
    write_wav(path, sine(), 8000)
    raw = bytearray(path.read_bytes())
    raw[22:24] = struct.pack("<H", 2)
    path.write_bytes(bytes(raw))
    with pytest.raises(AudioError, match="channels"):
        read_wav(path)


def _export(tmp_path, audio_s=3.0):
    w = TurnWriter(tmp_path, "c-1", call_started_at=T0)
    w.caller_turn(start=T0 + 0.5, end=T0 + 2.0, text="haan", stt_vendor="deepgram")
    w.agent_turn(start=T0 + 2.2, end=T0 + 2.8, text="ok", tts_vendor="murf")
    write_wav(w.audio_path("caller"), sine(audio_s), 8000, "mulaw")
    return tmp_path


def test_validate_clean_export(tmp_path):
    s = validate_export(_export(tmp_path))
    assert s.ok and s.calls == 1 and s.stt_ready_calls == 1 and not s.issues
    assert s.sample_rates == {8000: 1} and s.encodings == {"mulaw": 1}


def test_validate_catches_problems(tmp_path):
    root = _export(tmp_path, audio_s=1.0)  # audio shorter than the caller turn
    with (root / "turns.jsonl").open("a") as fh:
        fh.write("{not json\n")
        fh.write(json.dumps({"schema": SCHEMA_VERSION, "call_id": "c-1", "turn_index": 1,
                             "speaker": "agent", "call_started_at": T0, "start": T0 + 5,
                             "end": T0 + 4}) + "\n")
        fh.write(json.dumps({"schema": SCHEMA_VERSION, "call_id": "c-2"}) + "\n")
        fh.write(json.dumps({"schema": SCHEMA_VERSION, "call_id": "c-3", "turn_index": 0,
                             "speaker": "caller", "call_started_at": "2025-12-06T05:46:40",
                             "start": T0, "end": T0 + 1}) + "\n")
    msgs = [i.message for i in validate_export(root).issues if i.severity == "error"]
    assert any("not JSON" in m for m in msgs)
    assert any("end is before start" in m for m in msgs)
    assert any("duplicate turn_index" in m for m in msgs)
    assert any(m.startswith("missing") for m in msgs)
    assert any("offset" in m for m in msgs)
    assert any("caller turns run to" in m for m in msgs)


def test_mixed_only_is_skipped_with_warning(tmp_path):
    w = TurnWriter(tmp_path, "c-9", call_started_at=T0)
    w.caller_turn(start=T0 + 0.1, end=T0 + 0.4, stt_vendor="deepgram")
    write_wav(w.audio_path("mixed"), sine(), 8000)
    s = validate_export(tmp_path)
    assert s.ok and s.stt_ready_calls == 0
    assert [i.severity for i in s.issues] == ["warn"]


def test_validate_cli(tmp_path):
    from click.testing import CliRunner

    from proving_ground import cli

    ok = CliRunner().invoke(cli.main, ["export", "validate", str(_export(tmp_path))])
    assert ok.exit_code == 0 and "calls ready for STT 1" in ok.output
    (tmp_path / "turns.jsonl").write_text("{}\n")
    bad = CliRunner().invoke(cli.main, ["export", "validate", str(tmp_path)])
    assert bad.exit_code == 1
