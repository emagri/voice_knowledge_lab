# Input Triage Specification

## Purpose

Classifies every batch input — a local file or a URL — as text or media before
any heavy processing runs, and records the detected type as triage tags that
are reported to the user and persisted with the run.

## Requirements

### Requirement: Batch inputs are classified as text or media
The system SHALL classify a batch input as either text or media before any
resolution, transcription, or parsing step runs. For local files, the
classification SHALL be derived from the file's extension and content without
loading heavy models. For URLs, the system SHALL determine whether the URL
denotes remote media or fetchable text before downloading the full content.

#### Scenario: Local text file is classified as text
- **WHEN** the batch CLI is invoked with a local `.srt`, `.vtt`, or plain-text file
- **THEN** the input is classified as text and no media resolution or transcription is attempted

#### Scenario: Local audio/video file is classified as media
- **WHEN** the batch CLI is invoked with a local audio or video file
- **THEN** the input is classified as media and the existing audio pipeline runs

#### Scenario: Media URL is classified as media without a full download first
- **WHEN** the batch CLI is invoked with a URL that a media resolver recognizes
- **THEN** the input is classified as media and the resolution-to-MP3 path runs

#### Scenario: Text URL is classified as text
- **WHEN** the batch CLI is invoked with a URL that is not recognized as remote media
- **THEN** the input is classified as text and the text ingestion path runs

### Requirement: Media inputs are always assumed to contain speech
The system SHALL assume that every input classified as media contains speech.
No music-versus-speech classification SHALL be performed; a user whose media
input is music is expected to use the download-only mode to save the MP3 and
stop.

#### Scenario: No audio-type classification runs
- **WHEN** any media input is triaged
- **THEN** the system proceeds directly to the audio pipeline without analyzing whether the audio contains speech or music

### Requirement: Triage outcome is reported and persisted as tags
After triage, the system SHALL derive one or more tags stating the detected
input type (for example text format, media source), print them at the start of
the run, and persist them in the run directory so that downstream consumers
can read the detected type without re-inferring it.

#### Scenario: Tags are printed at run start
- **WHEN** a batch run begins triage
- **THEN** the CLI prints the detected input type as tags before the pipeline stages run

#### Scenario: Tags are persisted with the run
- **WHEN** a run completes
- **THEN** the run directory contains the triage tags of that run, readable by any consumer of run artifacts

#### Scenario: Unrecognizable input is reported, not guessed
- **WHEN** a batch input cannot be classified as text or media (for example an unreachable URL that yields no fetchable content)
- **THEN** the system reports which input failed triage and exits non-zero without running pipeline stages
