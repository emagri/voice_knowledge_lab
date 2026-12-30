# Batch Pipeline Specification

## Purpose

Defines the behavior of the batch pipeline (audio file → transcript → cleaned text → summary), focusing on fault tolerance for long recordings, incremental persistence of results, and bounded LLM calls.

## Requirements

### Requirement: Incremental artifact persistence
The batch pipeline SHALL create the run directory before processing begins and SHALL write each pipeline artifact to disk as soon as the step that produces it completes, so that a failure in a later step never destroys the results of earlier steps. The artifacts of a run are: the source audio (the resolved MP3 for remote media URL inputs, the copied input file for local media inputs), a raw turn list, a cleaned turn list, a summary, the speaker attribution record, and the run summary. The source audio SHALL be the first artifact written, before any pipeline step runs. The raw turn list SHALL be append-only, written turn by turn as it is produced.

#### Scenario: Cleaning fails after transcription succeeded
- **WHEN** transcription completes but a later step (cleaning or summarization) fails
- **THEN** the run directory exists and contains the raw turns written by the completed transcription step

#### Scenario: Successful run writes all artifacts
- **WHEN** all pipeline steps complete successfully
- **THEN** the run directory contains the raw turn list, the cleaned turn list, the summary, the speaker attribution record, and the run summary files

#### Scenario: URL run keeps the resolved audio on later failure
- **WHEN** a URL input has been resolved to audio and a later pipeline step fails
- **THEN** the run directory still contains the resolved source audio file

#### Scenario: Local media run keeps the copied audio on later failure
- **WHEN** a local media input has been copied into the run directory and a later pipeline step fails
- **THEN** the run directory still contains the copied audio file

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

### Requirement: Cleaning degradation preserves raw turn text

When a cleaning response cannot yield a plausible cleaned string for a turn, the cleaned output SHALL keep the raw text of that turn rather than replacing it with the unusable response content. The step metadata SHALL record how many turns were flagged this way, so the degradation is observable in the run summary.

#### Scenario: Unparseable response keeps raw text

- **WHEN** a cleaning response contains neither a parseable array of cleaned strings nor a recoverable numbered structure
- **THEN** every turn of that group keeps its raw text, and the step metadata records the flagged turns

#### Scenario: Numeric-only cleaning result is rejected

- **WHEN** a parsed cleaning result for a turn is only a number (for example a bare index echoed back)
- **THEN** that turn keeps its raw text instead of the numeric value, and the step metadata records the rejection

#### Scenario: Implausibly short cleaning result is rejected

- **WHEN** a parsed cleaning result for a turn whose raw text is long is drastically shorter than the raw text
- **THEN** that turn keeps its raw text, and the step metadata records the rejection

### Requirement: Numbered cleaning responses are recovered

When a cleaning response echoes the turn numbering format instead of returning a parseable array, the pipeline SHALL recover the text following each numbering marker as the cleaned string for that turn, provided the markers match the prompt numbering and appear in ascending order starting at zero. Inconsistent or partial structures SHALL fall back to the degradation behavior (raw text kept).

#### Scenario: Echoed numbered response is salvaged

- **WHEN** a cleaning response consists of the prompt's numbering markers followed by cleaned text, in ascending order from zero
- **THEN** the cleaned output contains the recovered text for each turn, not the raw fallback

#### Scenario: Inconsistent numbering falls back to raw text

- **WHEN** a cleaning response's numbering markers do not match the prompt numbering or are not in ascending order from zero
- **THEN** the affected turns keep their raw text and the step metadata records the flagged turns

### Requirement: Run mode recorded in outputs and directory name
The batch pipeline SHALL record the ingestion mode (`batch`) in
`run_summary.json`, and the run directory name SHALL carry the mode suffix
(`_batch`). The streaming pipeline SHALL record `stream` in
`stream_summary.json` and keep the `_stream` suffix on its run directory.
Download-mode invocations create no run directory and therefore record
nothing.

#### Scenario: Batch run directory is mode-suffixed
- **WHEN** a batch run starts
- **THEN** its run directory is named `<timestamp>_batch` and its
  `run_summary.json` records the mode as `batch`

#### Scenario: Stream run keeps mode suffix
- **WHEN** a stream run starts
- **THEN** its run directory is named `<timestamp>_stream` and its
  `stream_summary.json` records the mode as `stream`

#### Scenario: Two-second collision still resolved
- **WHEN** a run directory with the mode-suffixed name already exists
- **THEN** the pipeline appends a uniqueness suffix as before, and the mode
  suffix is preserved

### Requirement: Summary produced in the target language
The batch pipeline SHALL accept a target language (an ISO language code,
default `en`) that applies only to the summarization step: the summary SHALL
be produced in that language. Transcription and cleaning SHALL remain in the
input's original language regardless of the target language.

#### Scenario: Italian summary from English input
- **WHEN** an English recording is processed with target language `it`
- **THEN** the transcript and cleaned turns are English and the summary is
  Italian

#### Scenario: Default target language
- **WHEN** no target language is specified
- **THEN** the summary is produced in English

#### Scenario: Target language does not touch transcription
- **WHEN** a run specifies a target language different from the spoken
  language
- **THEN** transcription and cleaning outputs are unaffected by the target
  language setting

### Requirement: Ingestion mode is an explicit CLI selection
The CLI SHALL accept an explicit ingestion mode among `batch` (default),
`stream`, and `download`. Each mode SHALL require exactly the input it uses
(batch: a file/text/URL path; download: a URL; stream: none — the source
comes from configuration) and SHALL reject inapplicable options with a clear
error rather than ignoring them. Speaker correction (`--correct-run`) stays
outside the mode selection.

#### Scenario: Mode with its required input
- **WHEN** the CLI is invoked with `--mode batch` and an input path
- **THEN** the batch pipeline runs on that input

#### Scenario: Inapplicable option rejected
- **WHEN** `--mode stream` is invoked with an input path or a roster
- **THEN** the CLI reports the invalid combination and exits non-zero

#### Scenario: Download mode requires a URL
- **WHEN** `--mode download` is invoked with a local file path
- **THEN** the CLI reports the invalid combination and exits non-zero

### Requirement: Empty transcription fails the run

When the STT step produces zero transcript segments for a non-empty audio
input, the batch pipeline SHALL fail the run with an error that identifies the
failed step, the STT engine used, and the language used for transcription. It
SHALL NOT continue to diarization, cleaning, or summarization with an empty
transcript.

#### Scenario: Engine transcribes nothing

- **GIVEN** a non-empty audio file and an STT engine configured for a
  language the audio does not contain
- **WHEN** the engine returns zero transcript segments
- **THEN** the run fails with an error naming the STT step, the engine, and
  the language used, and no summary artifact is produced

#### Scenario: Genuinely silent audio

- **GIVEN** an audio file that contains no speech at all
- **WHEN** the STT engine returns zero transcript segments
- **THEN** the run fails with the same empty-transcription error, making the
  outcome explicit rather than producing an empty run

### Requirement: Transcription language recorded in run outputs

The batch pipeline SHALL record the language actually used for transcription
in the run summary: the requested or configured language when the engine
forces one language, and the detected language when the engine auto-detects.

#### Scenario: Forced-language engine

- **GIVEN** a run with a configured STT language
- **WHEN** the run completes or fails after transcription
- **THEN** the run summary records that language as the transcription language

#### Scenario: Auto-detecting engine

- **GIVEN** a run with the auto-detecting STT engine and no requested language
- **WHEN** transcription succeeds
- **THEN** the run summary records the language the engine detected

### Requirement: Target-language directive is verifiable

The summarization step SHALL make the target-language requirement explicit in
its prompt (naming the language, not only an ambiguous code) and SHALL verify
that the response is in the target language, retrying with a strengthened
directive up to a bounded number of attempts before reporting failure. The
retry count SHALL be small enough that a bounded-call run stays bounded.

#### Scenario: Response ignores the directive

- **GIVEN** a target language configured for summarization
- **WHEN** the first summarization response is not in the target language
- **THEN** the step retries with a strengthened directive and succeeds when a
  later response is in the target language

#### Scenario: Retry budget exhausted

- **GIVEN** a target language configured for summarization
- **WHEN** every response within the retry budget is not in the target
  language
- **THEN** the summarization step fails with an error naming the step and the
  target language, and the run reports the failure with partial artifacts

### Requirement: Local media inputs are copied into the run directory
For a batch run whose input is a local media file, the pipeline SHALL copy the input verbatim into the run directory as `00_audio.<original-extension>` before any pipeline step runs. The copy preserves the input's bytes and extension; no transcoding or re-encoding is performed. Text inputs get no audio artifact.

#### Scenario: Local MP3 input
- **WHEN** a batch run is launched with a local `.mp3` file
- **THEN** the run directory contains `00_audio.mp3`, byte-identical to the input

#### Scenario: Non-MP3 local input keeps its extension
- **WHEN** a batch run is launched with a local `.wav` file
- **THEN** the run directory contains `00_audio.wav` and no `00_audio.mp3`

#### Scenario: Text input has no audio artifact
- **WHEN** a batch run is launched with a text input
- **THEN** the run directory contains no `00_audio.*` file

### Requirement: Batch diarization is an explicit CLI toggle
The CLI SHALL accept a `--diarization` option with values `on` and `off` in batch mode, overriding the configuration's `diarization.enabled` setting for that run. The option SHALL be rejected in stream and download modes like other inapplicable options, and an invalid value SHALL be reported as an error.

#### Scenario: Flag overrides a disabled config
- **WHEN** the configuration has diarization disabled and the CLI is invoked with `--diarization on`
- **THEN** the run performs diarization

#### Scenario: Flag disables enabled config
- **WHEN** the configuration has diarization enabled and the CLI is invoked with `--diarization off`
- **THEN** the run skips diarization and the diarization record reports it disabled

#### Scenario: Inapplicable in stream mode
- **WHEN** the CLI is invoked with `--mode stream --diarization on`
- **THEN** the CLI reports the option does not apply to stream mode and exits non-zero

### Requirement: Pipeline reports step progress as it runs
The batch pipeline SHALL write a `progress.json` artifact into the run directory and update it whenever a step starts or finishes, recording for each step its state (`pending`, `running`, `done`, `failed`, or `skipped`) and its elapsed seconds once finished. The step list SHALL reflect the run kind (media steps for media runs, text-ingestion steps for text runs). Consumers of the run directory can follow a run's progress without parsing stdout.

#### Scenario: Progress visible mid-run
- **WHEN** a media batch run is in its transcription step
- **THEN** `progress.json` lists triage and media resolution as done, transcription as running, and the remaining steps as pending

#### Scenario: Completed steps carry durations
- **WHEN** a step finishes
- **THEN** `progress.json` records that step as done with its elapsed seconds

#### Scenario: Skipped steps are marked
- **WHEN** diarization is disabled for a media run
- **THEN** `progress.json` records the diarization step as skipped

#### Scenario: Failed step is marked
- **WHEN** a pipeline step fails
- **THEN** `progress.json` records that step as failed
