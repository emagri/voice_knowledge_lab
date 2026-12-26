# Spec Delta

## MODIFIED Requirements

### Requirement: Recording is segmented into turns

The system SHALL segment a batch recording into an ordered list of turns, each carrying an
index, a speaker label, and text; audio-derived turns additionally carry a start time and
an end time, while text-derived turns carry no times. Turn boundaries SHALL fall at
silences rather than mid-utterance for audio input. The output format SHALL be the same
regardless of whether speaker detection is enabled, so a single-speaker recording and a
multi-speaker meeting produce structurally identical output.

#### Scenario: Multi-speaker meeting produces multiple turns

- **WHEN** a recording containing several speech passages separated by silence is processed
- **THEN** the output is a list of more than one turn, each with a start time, an end time,
  a speaker label, and text

#### Scenario: Single-speaker recording still produces turns

- **WHEN** a recording spoken by one person, containing silences, is processed with speaker
  detection disabled
- **THEN** the output is a list of more than one turn, structurally identical to a
  multi-speaker output, with the same speaker label on every turn

#### Scenario: Turn times are absolute

- **WHEN** a recording is long enough to be transcribed in several slices
- **THEN** every turn's start and end time is measured from the beginning of the source
  recording, not from the beginning of its slice

#### Scenario: One transcription segment covering several speakers is split

- **WHEN** speaker detection is enabled and a transcription segment spans a speaker change
  whose incoming label persists for at least the minimum split duration
- **THEN** the segment becomes several turns at word boundaries, each turn carrying the
  label of the words it contains, and no turn mixes text from both sides of that change

#### Scenario: Brief label flicker does not split a turn

- **WHEN** the detector assigns a label for less than the minimum split duration between
  two longer spans
- **THEN** the transcription segment is not split at that point, because the short span is
  treated as detector noise rather than a speaker change

#### Scenario: Text-derived turns carry no times

- **WHEN** turns are produced from a text input rather than audio
- **THEN** the turns carry index, speaker label, and text with no start or end time, and
  they are valid batch artifacts
