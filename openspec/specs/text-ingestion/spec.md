# Text Ingestion Specification

## Purpose

Lets the batch pipeline accept text as input — from a local file or a URL —
parses it into speaker turns, and feeds those turns into the existing
cleaning and summarization stages, so text knowledge is processed like audio.

## Requirements

### Requirement: Text accepted as batch input from files and URLs
The system SHALL accept a local text file or a URL yielding text as a batch
input. A text input SHALL enter the pipeline at turn formation: no media
resolution, transcription, or speaker detection runs, and the cleaned and
summarized stages run exactly as they do for an audio run.

#### Scenario: Local text file runs the pipeline
- **WHEN** the batch CLI is invoked with a local text file
- **THEN** the system parses it into turns and produces the same run artifacts (raw turns, cleaned turns, summary) an audio run produces

#### Scenario: Text URL runs the pipeline
- **WHEN** the batch CLI is invoked with a URL classified as text
- **THEN** the content is fetched and parsed into turns, and the pipeline continues from turn formation

#### Scenario: Streaming mode does not apply to text
- **WHEN** streaming mode is requested with a text input
- **THEN** the system reports that text input is batch-only and exits non-zero

### Requirement: Structured formats are parsed deterministically
For inputs in structured subtitle formats (`.srt`, `.vtt`), the system SHALL
extract speaker labels and turn boundaries from the file itself, without any
language-model call. Consecutive blocks by the same speaker SHALL be merged
according to the same turn-boundary rules used for audio turns where the
format does not already define turns.

#### Scenario: Subtitle file becomes multi-speaker turns
- **WHEN** a `.srt` or `.vtt` file with labeled speakers is ingested
- **THEN** the output is a list of turns with the labels and text from the file, in source order, with no model inference

#### Scenario: Unlabeled structured content falls back to a constant label
- **WHEN** a structured-format input carries no speaker information
- **THEN** every turn carries the same constant speaker label

### Requirement: Web pages are extracted to readable text
When a text URL denotes an HTML page, the system SHALL extract the page's
readable text content (discarding navigation, scripts, and markup noise) and
treat the result as unstructured text for parsing.

#### Scenario: Article URL yields prose
- **WHEN** a text URL resolves to an HTML article page
- **THEN** the extracted readable text is parsed into turns, without markup fragments appearing in the turn text

### Requirement: Unstructured prose is parsed with language-model inference
For unstructured text, the system SHALL use the configured local language
model to determine whether the content is a monologue or a dialogue and to
assign speaker labels accordingly. A monologue SHALL produce turns all
carrying one constant label; a dialogue SHALL produce turns carrying distinct
labels per speaker. The inference SHALL be best-effort: if it fails or the
output cannot be parsed, the system SHALL fall back to a single constant
speaker label rather than aborting the run.

#### Scenario: Dialogue prose yields multiple speakers
- **WHEN** an unstructured text containing a conversation between two people is ingested
- **THEN** the turns carry two distinct speaker labels

#### Scenario: Monologue prose yields one speaker
- **WHEN** an unstructured article with no dialogue is ingested
- **THEN** every turn carries the same constant speaker label

#### Scenario: Inference failure degrades gracefully
- **WHEN** the language model is unavailable or returns output that cannot be parsed into turns
- **THEN** the run completes with all text parsed into turns under one constant speaker label, and the run records that inference degraded
