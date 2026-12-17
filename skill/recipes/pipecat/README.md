# Pipecat seam recipes

## Timing and export (PR 1)

The first draft pull request in a customer repo adds an observer that writes the
export contract (`turns.jsonl` plus one WAV per call side) and changes nothing else:
no prompt, tool, call-flow or vendor change. Copy `timing_observer.py` next to the
bot and wire it in as below. `proving_ground.export.writer` has no dependencies, so it can
be vendored as a single file if the team prefers not to add the package.

```python
from pipecat.processors.audio.audio_buffer_processor import AudioBufferProcessor
from timing_observer import TimingObserver

recorder = AudioBufferProcessor(num_channels=1)        # user and bot kept as separate tracks
timing = TimingObserver(export_dir=os.environ.get("PG_EXPORT_DIR", "exports"),
                        call_id=call_sid, stt=stt, tts=tts)
pipeline = Pipeline([transport.input(), stt, context_aggregator.user(), llm, tts,
                     transport.output(), recorder, context_aggregator.assistant()])
task = PipelineTask(pipeline, observers=[timing])

@recorder.event_handler("on_track_audio_data")
async def _save(_, user_audio, bot_audio, sample_rate, num_channels):
    timing.save_audio(user_audio, bot_audio, sample_rate)

@transport.event_handler("on_client_connected")
async def _start(*_):
    await recorder.start_recording()
```

What the observer records, all as wall-clock epoch seconds:

| Field | From |
|---|---|
| caller `start` / `end` | `VADUserStartedSpeakingFrame` / `VADUserStoppedSpeakingFrame` (`timestamp` minus `start_secs` / `stop_secs`) |
| caller `text`, `stt_final_at` | `TranscriptionFrame` (production STT output; never used as a reference) |
| `llm_first_token_at` | first `LLMTextFrame` after `LLMFullResponseStartFrame` |
| agent `start`, `tts_first_audio_at` / `end` | `BotStartedSpeakingFrame` / `BotStoppedSpeakingFrame` |
| agent `text` | the `TTSTextFrame`s spoken in that turn |
| vendor, model, voice | read from the `stt` and `tts` objects actually built |

Check the result with `pg export validate exports/` before any test reads it.
