"""Answering-machine detection on a second STT stream. Not the conversation STT."""

from livekit.plugins import deepgram


async def start_amd(ctx):
    detector_stt = deepgram.STT(model="nova-2-phonecall", language="en-US")
    return detector_stt
