# Incremental Cleaning Specification

## Purpose

Cleans raw transcript chunks incrementally using a bounded context window and maintains an append-only cleaned transcript log, allowing cleaning to lag behind transcription without data loss.

## Requirements

### Requirement: Incremental cleaning
The system SHALL clean each raw transcript chunk as it becomes available, without waiting for the full transcript.

#### Scenario: Cleaning a chunk as it arrives
- **WHEN** a raw transcript chunk is available to the cleaning stage
- **THEN** the system cleans it and produces cleaned text while the stream is still ongoing

### Requirement: Bounded context window
Each cleaning call SHALL include only the current chunk plus a small bounded window of preceding cleaned text, never the full transcript history.

#### Scenario: Cleaning a later chunk
- **WHEN** a chunk deep in the stream is cleaned
- **THEN** the cleaning prompt contains that chunk and only a limited window of prior cleaned text

### Requirement: Append-only cleaned transcript log
The system SHALL append cleaned text to an append-only cleaned transcript log, never overwriting or reordering previously written content.

#### Scenario: Appending cleaned output
- **WHEN** a chunk is cleaned
- **THEN** its cleaned text is appended to the cleaned log after all prior cleaned content

### Requirement: Cleaning may lag without data loss
The system SHALL allow the cleaning stage to lag behind transcription under load, while guaranteeing that no raw transcript data is lost and cleaning can complete afterwards.

#### Scenario: Cleaning falls behind the stream
- **WHEN** cleaning cannot keep up with transcription
- **THEN** transcription continues, the raw log keeps growing, and pending chunks are cleaned later without loss

### Requirement: Finalized cleaned transcript at end of stream
When the stream ends, the system SHALL flush all pending cleaning so the cleaned transcript log contains a complete, finalized transcript.

#### Scenario: Stream ends with pending cleaning
- **WHEN** the audio stream ends and some chunks are not yet cleaned
- **THEN** the system finishes cleaning them and produces a complete finalized cleaned transcript
