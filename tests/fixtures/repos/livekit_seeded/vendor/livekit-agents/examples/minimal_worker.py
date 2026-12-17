# Vendored subtree of livekit/agents. Upstream example, not our agent.
from livekit.agents import AgentSession
from livekit.plugins import deepgram

session = AgentSession(stt=deepgram.STT())
