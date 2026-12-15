# Spec Delta

## MODIFIED Requirements

### Requirement: Incremental artifact persistence
The batch pipeline SHALL create the run directory before processing begins and SHALL write each pipeline artifact to disk as soon as the step that produces it completes, so that a failure in a later step never destroys the results of earlier steps. The artifacts of a run are: a raw turn list, a cleaned turn list, a summary, the speaker attribution record, and the run summary. The raw turn list SHALL be append-only, written turn by turn as it is produced.

#### Scenario: Cleaning fails after transcription succeeded
- **WHEN** transcription completes but a later step (cleaning or summarization) fails
- **THEN** the run directory exists and contains the raw turns written by the completed transcription step

#### Scenario: Successful run writes all artifacts
- **WHEN** all pipeline steps complete successfully
- **THEN** the run directory contains the raw turn list, the cleaned turn list, the summary, the speaker attribution record, and the run summary files

### Requirement: Bounded LLM calls for long transcripts
The pipeline SHALL NOT send more transcript text to a single LLM call than the configured chunk budget. It SHALL split the work into bounded chunks, process each chunk with its own LLM call, and concatenate the per-chunk results into the step output. Chunking SHALL preserve enough context between consecutive chunks that sentence boundaries and references across chunk edges are not corrupted.

#### Scenario: Thirty-minute recording is cleaned
- **WHEN** a recording whose transcript exceeds the single-call budget is processed
- **THEN** the turns are split into multiple chunks, each chunk is cleaned with its own LLM call, and the cleaned output is the concatenation of the per-chunk results

#### Scenario: Short transcript is processed in one call
- **WHEN** a recording whose transcript fits within the single-call budget is processed
- **THEN** the pipeline performs exactly one LLM call for that step and the output is unchanged from the unchunked behavior

#### Scenario: A chunk boundary does not split a turn
- **WHEN** a list of turns exceeding the single-call budget is split into chunks
- **THEN** no chunk contains a partial turn

#### Scenario: Cleaning does not alter the turn list
- **WHEN** a turn list is cleaned in several chunks
- **THEN** the cleaned output contains exactly the turns of the input, with no turn added, removed, or merged

## ADDED Requirements

### Requirement: Cleaning preserves turn attribution

The cleaned output of the batch pipeline SHALL be a list of turns in which each turn keeps
the speaker label and start time of the turn it was cleaned from. Cleaning SHALL correct
punctuation, wording, and transcription errors without reassigning a turn to a different
speaker or moving its start time.

#### Scenario: Cleaned turns keep their attribution
- **WHEN** a run completes cleaning
- **THEN** every cleaned turn carries the same speaker label and start time as the
  corresponding raw turn

#### Scenario: A failed cleaning chunk leaves earlier turns intact
- **WHEN** cleaning fails while processing one chunk of a multi-chunk transcript
- **THEN** the error identifies the failing chunk, and the cleaned turns produced before
  the failure remain in the run directory

### Requirement: Diarization failure degrades rather than aborts

When speaker detection is enabled but cannot be performed, the batch pipeline SHALL NOT
fail the run. It SHALL complete the run, assigning the same speaker label to every turn,
and SHALL record that detection was unavailable in the run summary.

#### Scenario: Detection unavailable at run time
- **WHEN** speaker detection is enabled but the detection step cannot run
- **THEN** the run completes, writes a full cleaned turn list with one constant speaker
  label, and the run summary records that detection was unavailable

#### Scenario: Detection disabled by configuration
- **WHEN** speaker detection is disabled in the configuration
- **THEN** the run completes without attempting detection and without error