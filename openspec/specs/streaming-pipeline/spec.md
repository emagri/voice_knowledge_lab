# Streaming Pipeline Specification

## Purpose

Orchestrates the ingestion, transcription, and cleaning stages as decoupled workers with backpressure handling, lag observability, and end-of-stream finalization.

## Requirements

### Requirement: Decoupled stages via bounded queues
The pipeline SHALL connect stages through bounded queues so that a slow downstream stage does not stall audio capture or upstream stages.

#### Scenario: Downstream stage is slow
- **WHEN** a downstream stage processes more slowly than an upstream stage produces
- **THEN** audio capture continues and the backlog accumulates in the queue rather than blocking capture

### Requirement: Degrade backpressure policy
When processing falls behind the live stream, the pipeline SHALL keep the raw transcript real-time and treat cleaning as best-effort, completing it after the stream ends, rather than dropping raw audio content.

#### Scenario: Sustained overload
- **WHEN** processing cannot keep pace with the live stream for a sustained period
- **THEN** the raw transcript continues in real time and cleaning is deferred to complete afterwards

### Requirement: No raw transcript loss under backpressure
The pipeline SHALL not drop raw transcript segments under any backpressure condition.

#### Scenario: Overload with buffering
- **WHEN** the pipeline is overloaded but still running
- **THEN** every captured audio chunk is eventually transcribed and appended to the raw log

### Requirement: Per-stage lag observability
The pipeline SHALL expose per-stage lag, defined as the difference between stream time and the last processed time, so operators can tell whether the pipeline keeps pace.

#### Scenario: Observing lag during a run
- **WHEN** the pipeline is running
- **THEN** it reports the current lag for each stage against the live stream

### Requirement: Graceful shutdown preserving data
The pipeline SHALL stop cleanly on end-of-stream or user interruption, preserving all data processed up to that point.

#### Scenario: User interrupts the run
- **WHEN** the user stops the pipeline before the stream ends
- **THEN** the pipeline shuts down without losing already-transcribed or already-cleaned data
