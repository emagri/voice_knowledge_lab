# manual-text-editing Specification

## Purpose

Defines the manual-clean step: how user text edits to a completed run's turns
are recorded, how the manual-cleaned view artifact is regenerated, and the
terminal-overlay semantics that keep edits from triggering re-processing.

## ADDED Requirements

### Requirement: Text edits are recorded per turn
The system SHALL record user text edits for a completed run through the CLI's
post-hoc correction path as a turn-index-to-text map in `text_edits.json`,
applicable one turn at a time via repeatable `--edit-turn N="..."` options.
Recording SHALL be an idempotent union of prior and new edits; an edit whose
turn index is out of range, or whose text is empty, SHALL be rejected with an
error naming the offending edit. Edits are scoped to a single run directory.

#### Scenario: Editing one turn
- **WHEN** `--correct-run <dir> --edit-turn 3="corrected text"` is applied to
  a run whose cleaned turn list has more than three turns
- **THEN** `text_edits.json` records turn 3 with the new text and the command
  reports the recorded edit

#### Scenario: Re-applying the same edit is idempotent
- **WHEN** the same `--edit-turn` pair is applied twice
- **THEN** the recorded edits are unchanged after the second application

#### Scenario: Out-of-range turn index rejected
- **WHEN** `--edit-turn` names a turn index beyond the run's turn list
- **THEN** the CLI exits with an error naming the index and the valid range,
  and no artifact is written

#### Scenario: Edits do not carry across runs
- **WHEN** a different run is processed after an edit was applied
- **THEN** the new run's artifacts contain no record of the earlier edit

### Requirement: The manual-cleaned view is regenerated deterministically
The system SHALL regenerate `03_manual_cleaned_turns.json` as the cleaned
turn list with recorded text edits applied: only edited turns' text differs;
speaker labels, timestamps, and turn order are preserved. Regeneration SHALL
be deterministic, SHALL NOT invoke any LLM or transcription step, and SHALL
leave `01_raw_turns.jsonl` and `02_cleaned_turns.json` untouched.

#### Scenario: View reflects edits, evidence untouched
- **WHEN** an edit is applied to a run
- **THEN** `03_manual_cleaned_turns.json` contains the edited turn text while
  `01_raw_turns.jsonl` and `02_cleaned_turns.json` are byte-identical to
  before the edit

#### Scenario: Edits compose with speaker corrections
- **WHEN** a run already carries speaker overrides and a text edit is applied
- **THEN** the manual-cleaned view contains the corrected speaker labels and
  the edited text together

#### Scenario: Regeneration is deterministic
- **WHEN** the manual-cleaned view is regenerated twice from the same inputs
- **THEN** both outputs are identical

### Requirement: Manual-clean is a terminal overlay
Applying a text edit SHALL NOT trigger any downstream re-processing: the
summary and every other existing artifact remain as produced, and the edited
text is the final artifact of the run. Re-summarizing from the manual-cleaned
text is out of scope for this capability.

#### Scenario: Summary unchanged after an edit
- **WHEN** a text edit is applied to a completed run
- **THEN** the run's summary and all other pre-existing artifacts are
  unchanged, and no LLM call is made
