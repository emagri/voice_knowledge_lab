# Proposal

## Why

The clean step is an LLM call and can get text wrong (misheard words,
over-edits). Today the only post-hoc correction is speaker assignment
(`--correct-run --merge`); the user cannot fix the text content itself. This
adds a manual-clean step: the user edits turn text, the edits are recorded as
a pipeline step artifact, and a per-turn popup shows what the clean step and
the manual-clean step each changed in that text.

## What Changes

- Add per-turn text editing for completed runs via the CLI's post-hoc
  correction path: `--correct-run <dir> --edit-turn N="..."` (repeatable),
  recording edits in a new `text_edits.json` and regenerating a new
  `03_manual_cleaned_turns.json` view. `01_raw_turns.jsonl` and
  `02_cleaned_turns.json` are never modified by edits.
- Manual-clean is a **terminal overlay**: no LLM call, no summary
  regeneration; the edited text is the final artifact. Re-summarizing from the
  manual-cleaned text is a future explicit action, out of scope here.
- Frontend: inline per-turn text editing (invoked through the CLI, per the
  frontend contract), transcript panel showing the manual-cleaned view when
  present, and a per-turn control opening a popup with the clean-step and
  manual-clean-step changes to that turn's text (word-level diffs computed
  from run artifacts).
- Text edits compose with speaker corrections (the manual-cleaned view is
  built from the current cleaned turns, which may already carry speaker
  merges).

Out of scope: summary re-run on edit; re-summarize action; editing raw turns;
edits carrying across runs.

## Capabilities

### New Capabilities

- `manual-text-editing`: the manual-clean step — per-turn text edit records,
  the regenerated manual-cleaned view artifact, its terminal-overlay
  semantics, and run scoping.

### Modified Capabilities

- `frontend-app`: gains a post-hoc text editing and change-inspection
  requirement (editing UI, manual-cleaned view display, diff popup), under
  the existing CLI-only contract.

## Impact

- `src/voice_knowledge_lab/cli.py` (`--edit-turn` under `--correct-run`),
  new backend module for the edit record + view regeneration (mirroring
  `speaker_overrides.py`), `frontend/server.py`, `frontend/static/app.js` and
  `index.html` (editing UI, view selection, popup), README (editing flow and
  artifacts).
- New run artifacts: `text_edits.json`, `03_manual_cleaned_turns.json`.
- No new dependencies; no LLM calls added.
