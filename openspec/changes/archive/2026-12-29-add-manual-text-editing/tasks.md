# Tasks

## 1. Backend: edit record and manual-cleaned view

- [x] 1.1 Add the text-edits module mirroring `speaker_overrides.py`: load/merge/save `text_edits.json` (idempotent union, range and empty-text validation) and regenerate `03_manual_cleaned_turns.json` from `02_cleaned_turns.json` + edits (text-only diff, deterministic, no LLM)
- [x] 1.2 Wire repeatable `--edit-turn N="..."` into `--correct-run` in `cli.py`, with parse errors and out-of-range rejection writing nothing
- [x] 1.3 Tests: record idempotency/union, view regeneration, `01`/`02` untouched, composition with speaker overrides, out-of-range rejection, summary and other artifacts unchanged

## 2. Frontend: editing UI and change popup

- [x] 2.1 Add inline per-turn text editing; server invokes the CLI `--correct-run --edit-turn` pair (argv contract); transcript reloads with the edit
- [x] 2.2 Render `03_manual_cleaned_turns.json` in the transcript panel when present, falling back to the cleaned list
- [x] 2.3 Add the per-turn change popup: word-level diffs of clean (raw vs cleaned) and manual-clean (cleaned vs manual-cleaned), distinctly marked, computed from run artifacts
- [x] 2.4 Manual check: edit one and multiple turns; popup with and without manual edits; view fallback for runs without `03`

## 3. Documentation

- [x] 3.1 README: editing flow, new artifacts (`text_edits.json`, `03_manual_cleaned_turns.json`), popup usage, terminal-overlay semantics (no summary re-run)

## Workflow follow-up

- Future explicit action: re-summarize from the manual-cleaned text (separate change)
