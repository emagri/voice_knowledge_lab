# Spec Delta

## ADDED Requirements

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