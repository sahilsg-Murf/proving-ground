"""Collections agent: Hindi and English over Twilio."""

import os

from deepgram import LiveOptions
from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.runner import PipelineRunner
from pipecat.pipeline.task import PipelineParams, PipelineTask
from pipecat.processors.aggregators.openai_llm_context import OpenAILLMContext
from pipecat.serializers.twilio import TwilioFrameSerializer
from pipecat.services.deepgram.stt import DeepgramSTTService
from pipecat.services.elevenlabs.tts import ElevenLabsTTSService
from pipecat.services.openai.llm import OpenAILLMService
from pipecat.transports.websocket.fastapi import (
    FastAPIWebsocketParams,
    FastAPIWebsocketTransport,
)

from config import AGENT_CONFIG
from metrics_labels import record_turn
from prompts import load_system_prompt
from tools import register_tools


async def run_bot(websocket, stream_sid, call_sid):
    cfg = AGENT_CONFIG
    serializer = TwilioFrameSerializer(stream_sid=stream_sid, call_sid=call_sid)
    transport = FastAPIWebsocketTransport(
        websocket=websocket,
        params=FastAPIWebsocketParams(
            audio_in_enabled=True,
            audio_out_enabled=True,
            vad_analyzer=SileroVADAnalyzer(),
            serializer=serializer,
        ),
    )

    stt = DeepgramSTTService(
        api_key=os.getenv("DEEPGRAM_API_KEY"),
        live_options=LiveOptions(
            model="nova-3",
            language="multi",
            encoding="linear16",
            sample_rate=8000,
            interim_results=True,
            endpointing=300,
            keyterm=["EMI", "Lending Co.", "NACH", "foreclosure"],
        ),
    )

    voice_id = cfg["voice_profile"]["voice_id"]
    tts = ElevenLabsTTSService(
        api_key=os.getenv("ELEVENLABS_API_KEY"),
        voice_id=voice_id,
        model="eleven_flash_v2_5",
        sample_rate=8000,
    )

    llm = OpenAILLMService(api_key=os.getenv("OPENAI_API_KEY"), model="gpt-4o-mini")
    register_tools(llm)
    context = OpenAILLMContext([{"role": "system", "content": load_system_prompt()}])
    agg = llm.create_context_aggregator(context)

    pipeline = Pipeline(
        [transport.input(), stt, agg.user(), llm, tts, transport.output(), agg.assistant()]
    )
    task = PipelineTask(
        pipeline,
        params=PipelineParams(audio_in_sample_rate=8000, audio_out_sample_rate=8000),
    )
    record_turn(cfg)
    await PipelineRunner().run(task)


if __name__ == "__main__":
    import uvicorn

    from server import app

    uvicorn.run(app, host="0.0.0.0", port=8765)
