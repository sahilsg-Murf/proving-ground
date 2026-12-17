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

## Shadow and scorecards (PR 4)

`shadow_tts.py` sends a sample of live agent turns to the candidate TTS on a separate key.
The audio is dropped; only time to first audio and errors are kept, one line per turn in
`shadow.jsonl`. The live path calls `offer`, a plain function that queues and returns; a
full queue drops the turn. 429, 1008 and 4029 pause the shadow with exponential backoff.
`PG_SHADOW_OFF=1` stops new shadow work at once.

```python
from shadow_tts import ShadowTap, ShadowTee, pipecat_synth

tee = ShadowTee(pipecat_synth(lambda: CandidateTTS(api_key=shadow_key, ...)),
                vendor="<candidate>", share=0.15, log_path="shadow.jsonl")
await tee.start()
pipeline = Pipeline([..., llm, ShadowTap(tee, call_id), tts, transport.output(), ...])
```

`scorecard.py` writes one line per call to `scorecards.jsonl` when the call ends:
per-turn component times, voice-to-voice measured directly, vendor errors by component,
close codes, and client hang-ups counted apart. Feed it from the timing observer.

## Routing hook (PR 5)

`routing_hook.py` picks the vendor at call start from `pg_routing.json` or `PG_ROUTING`.
A call's bucket is a hash of its ID, so the split needs no shared state, and the choice is
stored in the call's metadata so each call keeps one vendor. To revert, set `"share": 0`
or `"force": "<incumbent>"`; the config is reread every 30 seconds, so every new call is
on the incumbent within a minute. A config that fails to parse keeps the last good one.
