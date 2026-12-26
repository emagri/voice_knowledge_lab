# Speaker Turns Specification

## Purpose

Establishes who spoke when: how a recording is divided into speaker turns, how each turn
is attributed to a speaker label or name, and how those attributions can be corrected
afterwards without re-running inference.

## Requirements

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

### Requirement: Speaker labels are derived from voice when detection is enabled

When speaker detection is enabled, the system SHALL assign each turn a label identifying
the voice that produced it, and SHALL reuse the same label for turns produced by the same
voice throughout the run. Labels SHALL be stable within a run and carry no identity
guarantee: they distinguish voices from one another, they do not identify people.

#### Scenario: Two voices receive two labels

- **WHEN** a recording contains speech from two distinguishable voices and speaker
  detection is enabled
- **THEN** the turns are labelled with two distinct labels, and turns from the same voice
  share one label

#### Scenario: Overlapping speech is not separated

- **WHEN** two voices speak simultaneously over part of the recording
- **THEN** the system produces output without error, assigning the overlapping span to at
  most one speaker; separating simultaneous voices is not required

### Requirement: A constant label is used when detection is disabled

When speaker detection is disabled, the system SHALL assign the same speaker label to every
turn, without performing voice analysis.

#### Scenario: Detection disabled

- **WHEN** a recording is processed with speaker detection disabled
- **THEN** every turn carries the same speaker label

### Requirement: A participant roster may name speakers

The system SHALL accept an optional roster naming the participants of a recording and,
when speaker detection is enabled, SHALL map detected labels to those names in order of
first appearance in the recording. The roster SHALL be treated as a hint: a disagreement
with the number of detected labels SHALL NOT prevent a complete turn list.

#### Scenario: Roster matches detected labels

- **WHEN** a roster naming three participants is supplied for a recording with three
  detected labels
- **THEN** each label is replaced by a name, ordered by first appearance in the recording

#### Scenario: Fewer names than detected labels

- **WHEN** a roster naming two participants is supplied for a recording with three
  detected labels
- **THEN** the run completes normally and writes a full turn list, without error

#### Scenario: Roster supplied while detection is disabled

- **WHEN** a roster is supplied for a run with speaker detection disabled
- **THEN** the run completes normally and writes a full turn list carrying the constant
  label, because no voice analysis was performed to attribute names

### Requirement: Speaker attribution is recorded for later correction

The system SHALL record, for each run, the mapping from detected labels to the names or
labels actually used in the output, and SHALL retain the unlabelled speaker spans it
derived, so that an attribution can be audited after the run.

#### Scenario: Mapping is persisted with the run

- **WHEN** a run completes
- **THEN** the run directory records which label or name was used for each detected
  speaker, and the speaker spans the detection produced

### Requirement: Speaker labels can be corrected without re-running inference

The system SHALL allow a user to correct the speaker attribution of a completed run after
the fact, stating that two detected labels refer to the same person. The correction SHALL
be applied without re-running transcription, speaker detection, or language-model calls,
and SHALL produce a corrected turn list for the same run.

#### Scenario: Two labels merged after a run

- **WHEN** a user states that two detected labels in a completed run are the same person
- **THEN** the run's corrected turn list attributes both sets of turns to one speaker,
  with no model inference performed

#### Scenario: Correction does not require editing the report

- **WHEN** a correction is applied
- **THEN** the correction is recorded separately from the generated turn list, so that the
  corrected list can be regenerated without the original generated file being hand-edited

#### Scenario: Corrections do not carry across runs

- **WHEN** a correction is applied to one run and a different recording is processed
- **THEN** the correction does not affect the new run's labels, because detected labels are
  only meaningful within the run that produced them

### Requirement: Turn length is bounded

The system SHALL NOT merge consecutive segments into a turn whose duration exceeds the configured maximum turn duration. When adding the next segment would exceed the maximum, the turn SHALL end at the last segment boundary within the maximum and the remaining segments SHALL start a new turn. The bound SHALL apply regardless of whether speaker detection is enabled, and a single segment whose duration alone exceeds the maximum SHALL remain one turn (segments are never split).

#### Scenario: Continuous audio produces multiple bounded turns

- **WHEN** a recording longer than the maximum turn duration contains no silence gaps that would otherwise split it, and speaker detection is disabled
- **THEN** the output is a list of more than one turn, and every turn except one possibly oversized single segment is within the maximum duration

#### Scenario: Bound applies with speaker detection enabled

- **WHEN** a recording is processed with speaker detection enabled and consecutive same-label segments would form a turn longer than the maximum duration
- **THEN** the turn is split at the last segment boundary within the maximum duration

#### Scenario: Oversized single segment is not split

- **WHEN** one transcription segment's duration alone exceeds the maximum turn duration
- **THEN** that segment remains a single turn