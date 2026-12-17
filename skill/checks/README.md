# Setup-check data

Vendor-specific facts live here and in `limits/`, nowhere else. The analyser in
`evaluator/proving_ground/setup/` is generic: it reads these files to learn which
classes, endpoints, parameters and values belong to which vendor.

| Folder | One file per | Holds |
|---|---|---|
| `providers/` | key provider | key name, used-for, scope-test request |
| `tts/` | TTS vendor | bindings (framework classes and their parameters), models, voices, formats, scripts |
| `stt/` | STT vendor | bindings, models and languages, encodings, endpointing, keywords, BVC flag |
| `bvc/` | noise filter | bindings, telephony variants |

Any value marked `confirm: true` has not been checked against the vendor's
published page yet. Milestone M0 replaces these files with ones generated from the
pinned limits pages.

## Binding fields
A binding maps a framework class (or a raw endpoint) to canonical fields. A field
may list several parameter paths; the first one present in the code wins. A dotted
path (`params.language`) reads a keyword of a nested call such as
`InputParams(language=...)` or `LiveOptions(...)`.

TTS fields: `model`, `voice`, `language`, `sample_rate`, `encoding`, `format`,
`tokenizer`, `host`.
STT fields: `model`, `language`, `sample_rate`, `encoding`, `interim`,
`endpointing`, `keywords`, `host`, `bvc`.

`nested_classes` tells the Stage 2 runner how to rebuild dotted plan arguments:
`{params: .InputParams}` means `params.*` arguments become
`<ServiceClass>.InputParams(...)`; a full dotted name such as `deepgram.LiveOptions`
is imported as is.
