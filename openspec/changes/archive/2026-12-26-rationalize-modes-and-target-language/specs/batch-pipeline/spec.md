# Spec Delta

## ADDED Requirements

### Requirement: Run mode recorded in outputs and directory name
The batch pipeline SHALL record the ingestion mode (`batch`) in
`run_summary.json`, and the run directory name SHALL carry the mode suffix
(`_batch`). The streaming pipeline SHALL record `stream` in
`stream_summary.json` and keep the `_stream` suffix on its run directory.
Download-mode invocations create no run directory and therefore record
nothing.

#### Scenario: Batch run directory is mode-suffixed
- **WHEN** a batch run starts
- **THEN** its run directory is named `<timestamp>_batch` and its
  `run_summary.json` records the mode as `batch`

#### Scenario: Stream run keeps mode suffix
- **WHEN** a stream run starts
- **THEN** its run directory is named `<timestamp>_stream` and its
  `stream_summary.json` records the mode as `stream`

#### Scenario: Two-second collision still resolved
- **WHEN** a run directory with the mode-suffixed name already exists
- **THEN** the pipeline appends a uniqueness suffix as before, and the mode
  suffix is preserved

### Requirement: Summary produced in the target language
The batch pipeline SHALL accept a target language (an ISO language code,
default `en`) that applies only to the summarization step: the summary SHALL
be produced in that language. Transcription and cleaning SHALL remain in the
input's original language regardless of the target language.

#### Scenario: Italian summary from English input
- **WHEN** an English recording is processed with target language `it`
- **THEN** the transcript and cleaned turns are English and the summary is
  Italian

#### Scenario: Default target language
- **WHEN** no target language is specified
- **THEN** the summary is produced in English

#### Scenario: Target language does not touch transcription
- **WHEN** a run specifies a target language different from the spoken
  language
- **THEN** transcription and cleaning outputs are unaffected by the target
  language setting

### Requirement: Ingestion mode is an explicit CLI selection
The CLI SHALL accept an explicit ingestion mode among `batch` (default),
`stream`, and `download`. Each mode SHALL require exactly the input it uses
(batch: a file/text/URL path; download: a URL; stream: none — the source
comes from configuration) and SHALL reject inapplicable options with a clear
error rather than ignoring them. Speaker correction (`--correct-run`) stays
outside the mode selection.

#### Scenario: Mode with its required input
- **WHEN** the CLI is invoked with `--mode batch` and an input path
- **THEN** the batch pipeline runs on that input

#### Scenario: Inapplicable option rejected
- **WHEN** `--mode stream` is invoked with an input path or a roster
- **THEN** the CLI reports the invalid combination and exits non-zero

#### Scenario: Download mode requires a URL
- **WHEN** `--mode download` is invoked with a local file path
- **THEN** the CLI reports the invalid combination and exits non-zero