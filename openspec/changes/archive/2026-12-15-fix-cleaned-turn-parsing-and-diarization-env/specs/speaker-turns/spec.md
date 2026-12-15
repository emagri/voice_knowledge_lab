# Spec Delta

## ADDED Requirements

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