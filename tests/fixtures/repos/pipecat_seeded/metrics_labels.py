from prometheus_client import Histogram

TURN_LATENCY = Histogram("turn_latency_seconds", "Turn latency", ["vendor", "voice"])


def record_turn(cfg, seconds: float = 0.0) -> None:
    # Reads the deprecated top-level "voice" key, not the voice_profile the TTS uses.
    TURN_LATENCY.labels(vendor="elevenlabs", voice=cfg["voice"]).observe(seconds)
