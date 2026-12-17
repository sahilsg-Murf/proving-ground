"""Hand-written Falcon client used for the IVR greeting."""

import json
import os

import websockets

MURF_URL = "wss://global.api.murf.ai/v1/speech/stream-input"


async def speak_greeting(text: str, voice_id: str):
    # A new connection for every utterance.
    async with websockets.connect(
        MURF_URL, additional_headers={"api-key": os.environ["MURF_API_KEY"]}
    ) as ws:
        await ws.send(json.dumps({"text": text, "context_id": "greeting"}))
        await ws.send(json.dumps({"voice_config": {"voiceId": voice_id}, "context_id": "greeting"}))
        async for message in ws:
            yield json.loads(message)
