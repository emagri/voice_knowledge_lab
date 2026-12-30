# batch-pipeline Spec Delta

## MODIFIED Requirements

### Requirement: Incremental artifact persistence
The batch pipeline SHALL create the run directory before processing begins and SHALL write each pipeline artifact to disk as soon as the step that produces it completes, so that a failure in a later step never destroys the results of earlier steps. The artifacts of a run are: the source audio (the resolved MP3 for remote media URL inputs, the copied input file for local media inputs), a raw turn list, a cleaned turn list, a summary, the speaker attribution record, and the run summary. The source audio SHALL be the first artifact written, before any pipeline step runs. The raw turn list SHALL be append-only, written turn by turn as it is produced.

#### Scenario: Cleaning fails after transcription succeeded
- **WHEN** transcription completes but a later step (cleaning or summarization) fails
- **THEN** the run directory exists and contains the raw turns written by the completed transcription step

#### Scenario: Successful run writes all artifacts
- **WHEN** all pipeline steps complete successfully
- **THEN** the run directory contains the raw turn list, the cleaned turn list, the summary, the speaker attribution record, and the run summary files

#### Scenario: URL run keeps the resolved audio on later failure
- **WHEN** a URL input has been resolved to audio and a later pipeline step fails
- **THEN** the run directory still contains the resolved source audio file

#### Scenario: Local media run keeps the copied audio on later failure
- **WHEN** a local media input has been copied into the run directory and a later pipeline step fails
- **THEN** the run directory still contains the copied audio file

## ADDED Requirements

### Requirement: Local media inputs are copied into the run directory
For a batch run whose input is a local media file, the pipeline SHALL copy the input verbatim into the run directory as `00_audio.<original-extension>` before any pipeline step runs. The copy preserves the input's bytes and extension; no transcoding or re-encoding is performed. Text inputs get no audio artifact.

#### Scenario: Local MP3 input
- **WHEN** a batch run is launched with a local `.mp3` file
- **THEN** the run directory contains `00_audio.mp3`, byte-identical to the input

#### Scenario: Non-MP3 local input keeps its extension
- **WHEN** a batch run is launched with a local `.wav` file
- **THEN** the run directory contains `00_audio.wav` and no `00_audio.mp3`

#### Scenario: Text input has no audio artifact
- **WHEN** a batch run is launched with a text input
- **THEN** the run directory contains no `00_audio.*` file

### Requirement: Batch diarization is an explicit CLI toggle
The CLI SHALL accept a `--diarization` option with values `on` and `off` in batch mode, overriding the configuration's `diarization.enabled` setting for that run. The option SHALL be rejected in stream and download modes like other inapplicable options, and an invalid value SHALL be reported as an error.

#### Scenario: Flag overrides a disabled config
- **WHEN** the configuration has diarization disabled and the CLI is invoked with `--diarization on`
- **THEN** the run performs diarization

#### Scenario: Flag disables enabled config
- **WHEN** the configuration has diarization enabled and the CLI is invoked with `--diarization off`
- **THEN** the run skips diarization and the diarization record reports it disabled

#### Scenario: Inapplicable in stream mode
- **WHEN** the CLI is invoked with `--mode stream --diarization on`
- **THEN** the CLI reports the option does not apply to stream mode and exits non-zero

### Requirement: Pipeline reports step progress as it runs
The batch pipeline SHALL write a `progress.json` artifact into the run directory and update it whenever a step starts or finishes, recording for each step its state (`pending`, `running`, `done`, `failed`, or `skipped`) and its elapsed seconds once finished. The step list SHALL reflect the run kind (media steps for media runs, text-ingestion steps for text runs). Consumers of the run directory can follow a run's progress without parsing stdout.

#### Scenario: Progress visible mid-run
- **WHEN** a media batch run is in its transcription step
- **THEN** `progress.json` lists triage and media resolution as done, transcription as running, and the remaining steps as pending

#### Scenario: Completed steps carry durations
- **WHEN** a step finishes
- **THEN** `progress.json` records that step as done with its elapsed seconds

#### Scenario: Skipped steps are marked
- **WHEN** diarization is disabled for a media run
- **THEN** `progress.json` records the diarization step as skipped

#### Scenario: Failed step is marked
- **WHEN** a pipeline step fails
- **THEN** `progress.json` records that step as failed