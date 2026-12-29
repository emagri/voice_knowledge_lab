# Spec Delta

## ADDED Requirements

### Requirement: Engine reports the language it transcribed in

Each batch STT engine SHALL report the language it actually transcribed in as
part of its result: the forced language when the engine recognizes one
language per run without auto-detection, and the detected language when the
engine auto-detects. When no segments are produced, the reported language
SHALL still reflect the language used, so callers can explain an empty
transcript.

#### Scenario: Forced-language engine result

- **GIVEN** the TinyASR engine running with a configured language
- **WHEN** transcription completes, with or without segments
- **THEN** the result reports that configured language as the language used

#### Scenario: Auto-detecting engine result

- **GIVEN** the auto-detecting engine with no requested language
- **WHEN** transcription completes
- **THEN** the result reports the language the engine detected