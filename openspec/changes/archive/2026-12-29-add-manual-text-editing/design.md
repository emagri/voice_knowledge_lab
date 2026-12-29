# Design

## Context

See proposal.md — Why. Current state: post-hoc corrections live outside the
mode system behind `--correct-run` (`cli.py`), with `speaker_overrides.py` as
the precedent: record edits separately, regenerate deterministically, keep
model artifacts untouched. `--correct-run --merge` rewrites
`02_cleaned_turns.json` in place (speaker labels only). Cleaning never adds,
removes, or merges turns (batch-pipeline spec), so turn indices are stable
across `01_raw_turns.jsonl` and `02_cleaned_turns.json`. The frontend reads
`02_cleaned_turns.json` (raw fallback) and couples to the CLI through argv
only.

## Goals / Non-Goals

**Goals:**
- Edit record + regenerated view as first-class run artifacts; evidence
  (`01`, `02`) immutable under edits.
- Same CLI-only contract and idempotent-record pattern as speaker
  corrections; zero LLM calls.

**Non-Goals:**
- Summary re-run / re-summarize action (future explicit feature).
- Editing raw turns; edits across runs; character-level diffing.

## Decisions

1. **Artifacts**: `text_edits.json` (turn-index → text record, idempotent
   union) + `03_manual_cleaned_turns.json` (regenerated view). The numbered
   view keeps the manual-clean step visible in the chain; the record file
   mirrors `speaker_overrides.json` naming. Alternative — folding edits into
   `02` like speaker merges — rejected: the diff popup needs the clean step's
   output intact.

2. **CLI surface**: repeatable `--edit-turn N="..."` under `--correct-run`,
   reusing the post-hoc path that already takes precedence over modes.
   Alternative — a standalone `--manual-clean` flag — rejected to keep one
   post-hoc correction surface.

3. **Edit key = turn index**: stable by the cleaning contract; validated
   against the run's turn count at write time (out-of-range rejected, nothing
   written). Alternative — content hashes — rejected as brittle under edits.

4. **View regeneration**: `03` = current `02` (which may already carry
   speaker merges) with edited text swapped in; only `text` differs. Written
   by the same CLI invocation that records the edit; deterministic.

5. **Frontend**: inline per-turn editing (textarea on the turn), server
   proxies the CLI invocation (argv contract); panel prefers `03` when
   present; popup computed client-side from `01`/`02`/`03` with word-level
   diffs, clean changes and manual changes distinctly marked.

## Risks / Trade-offs

- [Turn-index fragility if a future change alters turn counts] → range
  validation + tests; indices are run-local positional keys over an
  append-only raw log.
- [Diff noise from LLM paraphrasing makes the popup busy] → word-level diff;
  inspection aid, not a correctness contract.
- [Frontend tempted to write artifacts directly] → existing CLI-only
  contract requirement already forbids it; server proxies the CLI.
- [Editing a run whose summary already reflected old text] → accepted:
  terminal overlay; re-summarize is a future explicit action.

## Open Questions

- Export format for the edited text (e.g. plain transcript export) — future
  addition, does not affect specs or tasks here.
