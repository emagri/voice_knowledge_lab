# frontend-app Spec Delta

## ADDED Requirements

### Requirement: Post-hoc text editing and change inspection
The frontend SHALL allow the user to edit the text of one or more turns of a
completed run by invoking the CLI's `--correct-run --edit-turn` flags, SHALL
display the manual-cleaned view when present (cleaned list otherwise), and
SHALL offer a per-turn control opening a popup showing what the clean step
and the manual-clean step each changed in that turn's text, computed from the
run artifacts.

#### Scenario: Editing a turn's text
- **WHEN** the user edits a turn's text in a completed run and confirms
- **THEN** the frontend invokes the CLI with `--correct-run` and the
  corresponding `--edit-turn` pair, and the transcript reloads showing the
  edited text

#### Scenario: Manual-cleaned view preferred when present
- **WHEN** the user inspects a run that has `03_manual_cleaned_turns.json`
- **THEN** the transcript panel renders the manual-cleaned view

#### Scenario: Change popup for a turn
- **WHEN** the user opens the change popup for a turn
- **THEN** the popup shows the clean step's changes to that turn's text
  (raw vs cleaned) and the manual-clean step's changes (cleaned vs
  manual-cleaned), each edit distinctly marked

#### Scenario: Popup with no manual edits
- **WHEN** the user opens the change popup for a turn of a run with no
  recorded text edits
- **THEN** the popup shows the clean step's changes and reports that the
  manual-clean step changed nothing
