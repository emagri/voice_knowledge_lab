# Incremental Transcription Specification

## Purpose

Transcribes audio chunks incrementally as they arrive and maintains an append-only raw transcript log that serves as the source of truth for downstream stages.

## Requirements

### Requirement: Incremental transcription
The system SHALL transcribe each audio chunk as it becomes available, without waiting for the full audio stream to complete.

#### Scenario: Transcribing a chunk during the stream
- **WHEN** an audio chunk is delivered to the transcription stage
- **THEN** the system transcribes it and produces text while the stream is still ongoing

### Requirement: Append-only raw transcript log
The system SHALL append each transcribed segment to an append-only raw transcript log, never overwriting or reordering previously written segments.

#### Scenario: Appending a new segment
- **WHEN** a chunk is transcribed
- **THEN** its text is appended to the raw transcript log after all prior segments

### Requirement: Segment time metadata
Each raw transcript segment SHALL record its position within the source audio so segments can be aligned back to the timeline.

#### Scenario: Locating a segment in time
- **WHEN** a segment is written to the raw log
- **THEN** it includes the start and end offsets of the audio it was transcribed from

### Requirement: Stream-order preservation
Raw transcript segments SHALL be appended in the order the audio arrived in the stream.

#### Scenario: Chunks arrive out of nominal order
- **WHEN** chunks are processed by the transcription stage
- **THEN** segments appear in the raw log in stream arrival order

### Requirement: Resumability from the raw log
The raw transcript log SHALL allow the pipeline to resume processing from the last written position after an interruption.

#### Scenario: Restarting after interruption
- **WHEN** the pipeline is restarted after an interruption
- **THEN** it can determine the last processed position from the raw log and continue from there
