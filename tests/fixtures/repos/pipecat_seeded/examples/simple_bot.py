"""Example from the Pipecat docs, kept for reference."""

import os

from pipecat.services.elevenlabs.tts import ElevenLabsHttpTTSService

tts = ElevenLabsHttpTTSService(
    api_key=os.getenv("ELEVENLABS_API_KEY"), voice_id="21m00Tcm4TlvDq8ikWAM"
)
