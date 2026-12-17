"""Support agent worker: Hindi and English over LiveKit SIP."""

from livekit.agents import AgentSession, JobContext, RoomInputOptions, WorkerOptions, cli, stt
from livekit.plugins import assemblyai, deepgram, noise_cancellation, silero

from agent.amd import start_amd
from agent.prompt_loader import load_agent
from agent.providers.tts_factory import build_tts
from agent.telemetry import record_voice
from agent.tools import SupportAgent


async def entrypoint(ctx: JobContext):
    await ctx.connect()
    cfg = await load_agent(ctx.room.name)

    session = AgentSession(
        stt=stt.FallbackAdapter(
            [
                deepgram.STT(
                    model="nova-3",
                    language="multi",
                    interim_results=True,
                    endpointing_ms=300,
                    sample_rate=8000,
                    keyterms=["order number", "repair visit", "Electronics Co."],
                ),
                assemblyai.STT(),
            ]
        ),
        tts=build_tts(cfg),
        vad=silero.VAD.load(),
        preemptive_generation=True,
    )
    record_voice(cfg)
    await start_amd(ctx)
    await session.start(
        room=ctx.room,
        agent=SupportAgent(instructions=cfg["instructions"]),
        room_input_options=RoomInputOptions(noise_cancellation=noise_cancellation.BVCTelephony()),
    )


if __name__ == "__main__":
    cli.run_app(WorkerOptions(entrypoint_fnc=entrypoint))
