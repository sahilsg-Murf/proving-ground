# LiveKit seam recipes

## Timing and export (PR 1)

Not written yet. It must produce the same contract as the Pipecat recipe: one
`turns.jsonl` line per turn through `proving_ground.export.writer.TurnWriter`, with
absolute timestamps and the vendor, model and voice of the objects actually built,
plus `audio/<call_id>.caller.wav` and `.agent.wav` recorded per side. It lands once it
has been checked against a running LiveKit agent, with a test like
`tests/test_recipes.py`.
