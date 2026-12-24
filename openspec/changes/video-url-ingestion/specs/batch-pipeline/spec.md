# Spec Delta

## MODIFIED Requirements

### Requirement: Incremental artifact persistence
The batch pipeline SHALL create the run directory before processing begins and SHALL write each pipeline artifact to disk as soon as the step that produces it completes, so that a failure in a later step never destroys the results of earlier steps. The artifacts of a run are: the resolved source audio (only when the input is a remote media URL), a raw turn list, a cleaned turn list, a summary, the speaker attribution record, and the run summary. The resolved source audio SHALL be the first artifact written, before any pipeline step runs. The raw turn list SHALL be append-only, written turn by turn as it is produced.

#### Scenario: Cleaning fails after transcription succeeded
- **WHEN** transcription completes but a later step (cleaning or summarization) fails
- **THEN** the run directory exists and contains the raw turns written by the completed transcription step

#### Scenario: Successful run writes all artifacts
- **WHEN** all pipeline steps complete successfully
- **THEN** the run directory contains the raw turn list, the cleaned turn list, the summary, the speaker attribution record, and the run summary files

#### Scenario: URL run keeps the resolved audio on later failure
- **WHEN** a URL input has been resolved to audio and a later pipeline step fails
- **THEN** the run directory still contains the resolved source audio file