# Batch Pipeline Specification

## Purpose

Defines the behavior of the batch pipeline (audio file → transcript → cleaned text → summary), focusing on fault tolerance for long recordings, incremental persistence of results, and bounded LLM calls.

## ADDED Requirements

### Requirement: Incremental artifact persistence
The batch pipeline SHALL create the run directory before processing begins and SHALL write each pipeline artifact (raw transcript, cleaned text, summary, run summary) to disk as soon as the step that produces it completes, so that a failure in a later step never destroys the results of earlier steps.

#### Scenario: Cleaning fails after transcription succeeded
- **WHEN** transcription completes but a later step (cleaning or summarization) fails
- **THEN** the run directory exists and contains the raw transcript written by the completed transcription step

#### Scenario: Successful run writes all artifacts
- **WHEN** all pipeline steps complete successfully
- **THEN** the run directory contains the raw transcript, cleaned text, summary, and run summary files

### Requirement: Bounded LLM calls for long transcripts
The batch pipeline SHALL NOT send a transcript longer than the configured chunk budget to a single LLM call; it SHALL split long transcripts into bounded chunks, process each chunk with its own LLM call, and concatenate the per-chunk results into the step output. Chunking SHALL preserve enough context between consecutive chunks that sentence boundaries and references across chunk edges are not corrupted.

#### Scenario: Thirty-minute recording is cleaned
- **WHEN** a recording whose transcript exceeds the single-call budget is processed
- **THEN** the transcript is split into multiple chunks, each chunk is cleaned with its own LLM call, and the cleaned output is the concatenation of the per-chunk results

#### Scenario: Short transcript is processed in one call
- **WHEN** a recording whose transcript fits within the single-call budget is processed
- **THEN** the pipeline performs exactly one LLM call for that step and the output is unchanged from the unchunked behavior

### Requirement: Bounded integer token budget
Every LLM call made by the pipeline SHALL request an integer maximum token count derived from the call's input and a configured upper cap, so that no single call can request an unbounded generation.

#### Scenario: Very long input produces a capped request
- **WHEN** the pipeline issues an LLM call for an input whose derived token estimate exceeds the configured cap
- **THEN** the request asks for at most the configured cap tokens, and the value sent is an integer

### Requirement: Explicit thinking control
The pipeline SHALL support disabling model thinking (reasoning) output per LLM step through configuration, with thinking disabled by default for the cleaning and summarization steps, and SHALL verify that responses contain no reasoning content; if reasoning content is present despite the request, the pipeline SHALL surface it in the step metadata so the discrepancy is observable.

#### Scenario: Cleaner runs with thinking disabled
- **WHEN** the cleaning step runs with the default configuration
- **THEN** the LLM request disables thinking and the response contains no reasoning content

#### Scenario: Server ignores the thinking-disabled request
- **WHEN** the LLM server returns reasoning content despite thinking being requested as disabled
- **THEN** the step metadata records that reasoning content was received, and the cleaned output excludes the reasoning content

### Requirement: Failure reporting preserves partial work
When a pipeline step fails, the pipeline SHALL report which step failed, which chunk failed when chunking is active, and the location of the run directory containing any artifacts written before the failure.

#### Scenario: A chunk fails mid-cleaning
- **WHEN** the cleaning of one chunk raises an error during a chunked cleaning run
- **THEN** the error message identifies the failing step and chunk, and the run directory with the raw transcript remains on disk
