# Spec Delta

## MODIFIED Requirements

### Requirement: Download-only mode saves a local MP3 without running the pipeline
The CLI SHALL support the `download` ingestion mode (`--mode download`) that
resolves a URL input to a local MP3 and stops: no run directory, no pipeline
step. The MP3 goes to a configurable downloads directory named after the
media title by default; `--output PATH` overrides the destination. The mode
applies to URL inputs only; a local file path SHALL be rejected with a clear
error. The former `--download-only` flag is removed (**BREAKING**): migrate
by using `--mode download`.

#### Scenario: Download-only saves the MP3 and stops
- **WHEN** the CLI is invoked with a URL and `--mode download`
- **THEN** a local MP3 of the media audio is saved and no transcription,
  cleaning, or summarization runs and no run directory is created

#### Scenario: Output path override
- **WHEN** `--mode download` is combined with `--output PATH`
- **THEN** the MP3 is saved at that path

#### Scenario: Download-only with a local file is rejected
- **WHEN** `--mode download` is combined with a local file path input
- **THEN** the CLI reports the invalid combination and exits non-zero
  without resolving or converting anything

#### Scenario: Batch mode with a URL runs the pipeline
- **WHEN** the CLI is invoked with a media URL in the default (batch) mode
- **THEN** the URL is resolved to audio and the batch pipeline runs on it,
  exactly as before