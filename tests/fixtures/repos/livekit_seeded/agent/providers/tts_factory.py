from livekit.plugins import cartesia


def build_tts(cfg):
    return cartesia.TTS(
        model="sonic-2",
        voice=cfg["voice_profile"]["voice_id"],
        language="hi",
        sample_rate=24000,
    )
