"""Hand-written Falcon client used for the IVR greeting."""

import json
import os

import websockets

MURF_URL = "wss://global.api.murf.ai/v1/speech/stream-input"


class GreetingClient:
    """One connection per call, reused for every greeting turn."""

    def __init__(self):
        self.ws = None

    async def open_connection(self):
        self.ws = await websockets.connect(
            MURF_URL, additional_headers={"api-key": os.environ["MURF_API_KEY"]}
        )

    async def speak_greeting(self, text: str, voice_id: str):
        await self.ws.send(
            json.dumps({"voice_config": {"voiceId": voice_id}, "context_id": "greeting"})
        )
        await self.ws.send(json.dumps({"text": text, "context_id": "greeting"}))
