# stt-engines Specification

## Purpose

Defines the selectable batch transcription engine: how the engine is chosen,
the language semantics each engine imposes, how model packs are acquired and
cached, and how the optional dependency is packaged.

## ADDED Requirements

### Requirement: Selectable batch transcription engine
The batch pipeline SHALL support two transcription engines — faster-whisper
and TinyASR — selected by an `--stt-engine` CLI flag that overrides an
`stt.engine` configuration default. An unrecognized engine value SHALL be
rejected with an error. The engine used SHALL be recorded in the run's outputs
alongside the run mode.

#### Scenario: Flag overrides configuration
- **WHEN** the configuration default is `faster-whisper` and the run is
  launched with `--stt-engine tinyasr`
- **THEN** the batch transcription runs with TinyASR

#### Scenario: Invalid engine rejected
- **WHEN** the run is launched with `--stt-engine` set to a value that is
  neither `faster-whisper` nor `tinyasr`
- **THEN** the CLI exits with an error naming the invalid value and the
  accepted values

#### Scenario: Engine recorded in outputs
- **WHEN** a batch run completes
- **THEN** the run outputs record which transcription engine produced the
  raw turns

### Requirement: Engine selection applies to batch mode only
The `--stt-engine` option SHALL be accepted in batch mode only. In stream and
download modes the option SHALL be rejected rather than silently ignored,
consistent with the project's explicit-mode rule; streaming transcription
remains on faster-whisper.

#### Scenario: Engine option rejected in stream mode
- **WHEN** the run is launched with `--mode stream` and `--stt-engine`
- **THEN** the CLI rejects the option as not applicable to stream mode

### Requirement: TinyASR recognizes exactly one language per run
The TinyASR engine SHALL recognize one language per run and SHALL NOT
auto-detect. The default language SHALL be `it`, covered by the default
language pack `en-es-it-pt` (English, Spanish, Italian, Portuguese). A
different configured or requested language SHALL select the pack that contains
it. The faster-whisper engine SHALL keep its existing behavior, including
per-slice auto-detection when no language is given.

#### Scenario: Default language and pack
- **WHEN** a TinyASR batch run is launched with no language hint
- **THEN** recognition uses language `it` from the `en-es-it-pt` pack

#### Scenario: Language outside the default pack
- **WHEN** a TinyASR batch run is launched with a language not contained in
  `en-es-it-pt`
- **THEN** the engine uses the language pack that contains that language

#### Scenario: faster-whisper auto-detection unchanged
- **WHEN** a faster-whisper batch run is launched with no language hint
- **THEN** transcription auto-detects the language per slice as before

### Requirement: TinyASR model packs are acquired on first use
The TinyASR engine SHALL download the selected language pack and its shared
voice-activity model on first use into a checksum-verified local cache, and
SHALL reuse the cache on later runs. It SHALL support offline operation from
explicit local model files and MUST NOT require manual acceptance of model
conditions on any hub. When offline with no usable cache or local files, it
SHALL fail with an error naming the missing model files.

#### Scenario: First-use download and reuse
- **WHEN** a TinyASR run is launched and the pack is not yet cached
- **THEN** the pack is downloaded once, cached, and later runs load from the
  cache without network access

#### Scenario: Offline with local files
- **WHEN** a TinyASR run is launched offline with explicit local model files
- **THEN** recognition proceeds from the local files

#### Scenario: Offline without cache fails clearly
- **WHEN** a TinyASR run is launched offline with no cached and no local
  model files
- **THEN** the run fails with an error naming the missing model files

### Requirement: TinyASR support is an optional dependency
TinyASR support SHALL be provided by an optional dependency extra following
the existing optional-extra pattern (lazy import, default install and test
suite never require it). Selecting the TinyASR engine when the extra is not
installed SHALL fail with an error naming the extra to install.

#### Scenario: Engine selected without the extra
- **WHEN** `--stt-engine tinyasr` is used on an install without the TinyASR
  extra
- **THEN** the CLI fails with an error naming the extra and the install
  command

#### Scenario: Default install unaffected
- **WHEN** the default install runs the test suite
- **THEN** no TinyASR package is required or imported

### Requirement: Engines are interchangeable for downstream stages
Both engines SHALL produce the batch STT output contract — transcript
segments with absolute offsets in the source recording and word-level
timings — so that cleaning, speaker turns, and summarization are
engine-agnostic and unchanged by the engine choice.

#### Scenario: Same output schema from either engine
- **WHEN** the same audio file is transcribed with each engine
- **THEN** both runs produce segments and word timings in the same schema,
  and the downstream pipeline steps behave identically
