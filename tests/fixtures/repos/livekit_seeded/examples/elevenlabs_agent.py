"""Spike from the hackathon. Not deployed."""

from livekit.agents import tts
from livekit.plugins import elevenlabs, openai

DEEPGRAM_API_KEY = "dg_fixture_not_a_real_key_00000001"

fallback = tts.StreamAdapter(tts=openai.TTS(), sentence_tokenizer=None)
voice = elevenlabs.TTS(voice_id="21m00Tcm4TlvDq8ikWAM", model="eleven_turbo_v2_5")
