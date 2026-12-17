from prometheus_client import Counter

CALLS = Counter("calls_total", "Calls", ["vendor", "voice"])


def record_voice(cfg) -> None:
    CALLS.labels(vendor=cfg["tts_vendor"], voice=cfg["voice_profile"]["voice_id"]).inc()
