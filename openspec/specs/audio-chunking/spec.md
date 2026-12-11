# Audio Chunking Specification

## Purpose

Segments a continuous audio stream into discrete chunks suitable for transcription, preserving boundary context and guaranteeing no audio is lost between chunks.

## Requirements

### Requirement: Chunk emission on silence boundary
The chunker SHALL emit a chunk when a silence or pause boundary is detected in the stream, so chunks align with natural speech breaks.

#### Scenario: Speech pause triggers a chunk
- **WHEN** a silence boundary longer than the configured pause threshold is detected
- **THEN** the chunker emits the accumulated audio as a chunk

### Requirement: Maximum duration cap
The chunker SHALL emit a chunk when the accumulated audio reaches a configured maximum duration, even if no silence boundary has occurred.

#### Scenario: Long uninterrupted speech
- **WHEN** continuous speech exceeds the configured maximum chunk duration
- **THEN** the chunker emits a chunk at the cap so chunks stay bounded

### Requirement: Boundary overlap
The chunker SHALL prepend a small overlap of the preceding audio to each chunk after the first, to preserve context across chunk boundaries.

#### Scenario: Cutting between chunks
- **WHEN** a chunk is emitted and a following chunk begins
- **THEN** the following chunk starts with a short overlap of the previous chunk's tail

### Requirement: No audio loss between chunks
The chunker SHALL provide continuous coverage of the input stream such that no audio frames are dropped between consecutive chunks.

#### Scenario: Sequential chunks cover the stream
- **WHEN** consecutive chunks are emitted over a continuous stream
- **THEN** the union of their time ranges covers the full stream without gaps

### Requirement: Chunk time metadata
Each emitted chunk SHALL carry its time range (start and end offsets) within the source audio.

#### Scenario: Inspecting an emitted chunk
- **WHEN** a chunk is emitted
- **THEN** it includes the start and end offsets of the audio it contains
