"""Proof of concept from March: Cartesia over HTTP. Not deployed."""

from pipecat.services.cartesia.tts import CartesiaHttpTTSService
from pipecat.services.deepgram.stt import DeepgramSTTService

tts = CartesiaHttpTTSService(
    api_key="sk_car_fixture_not_a_real_key_0001",
    voice_id="694f9389-aac1-45b6-b726-9d9369183238",
    model="sonic-2",
)
stt = DeepgramSTTService(api_key="")
