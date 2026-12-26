# Design

## Context

See proposal.md — Why. Today the CLI infers behavior from flags:
`--stream` switches to the streaming pipeline, `--download-only` resolves a
URL and exits, and everything else is the batch path. The positional input
is silently ignored in stream mode; `--roster` is silently ignored in stream
mode. The frontend mirrors this with a "Streaming mode" checkbox
(`frontend/server.py` `LaunchRequest.stream`). Run directories are named
`<timestamp>` (batch) and `<timestamp>_stream` (stream); the frontend
discovers a run by diffing `data/runs/` before/after launch, so name
schemes are free as long as exactly one new directory appears per run.

## Goals / Non-Goals

**Goals**

- One explicit mode selection on both CLI and frontend; per-mode option
  validation (reject, not ignore).
- Target language plumbed to the summarizer only.
- Mode visible in artifacts (`run_summary.json` / `stream_summary.json`) and
  run directory names.

**Non-Goals**

- No summarization or graph in streaming mode.
- No concept-map wiring (separate open idea in TODO.md).
- No new language pairs beyond `en`/`it` in the UI; the CLI accepts any ISO
  code for target language.
- `--correct-run`/`--merge` untouched.

## Decisions

1. **Explicit `--mode {batch,stream,download}`, default `batch`.** Replaces
   `--stream` and `--download-only` (breaking; README and frontend update in
   the same change). Alternative kept: infer mode from flags as today —
   rejected because it is the current source of silent-ignore bugs. A hidden
   compatibility alias is deliberately not provided: this is a local tool
   with one user, and the README is the migration path.

2. **Validation via a per-mode option table in `cli.py`.** A small mapping
   `{mode: {allowed: [...], input: required|url-only|none}}` drives
   pre-flight checks with explicit error messages. Alternative: argparse
   subparsers (`vkl batch ...`, `vkl stream ...`) — cleaner argparse-wise,
   but a bigger diff and it changes invocation habits; a flat `--mode` keeps
   the positional input and existing flag names.

3. **`--target-language` is a CLI argument only, not per-step config.** The
   summarizer receives it and appends an instruction to its system prompts
   ("Write the summary in <language>. Keep quoted transcript text in the
   original language."). Alternative: config key `llm.steps.summarizer.
   language` — rejected because language is a per-run property of the input,
   not a property of the model; a config default (`output.target_language`
   fallback of `en`) may be added later if needed.

4. **Mode recorded as `mode` key in run summaries; directory suffix added to
   batch (`_batch`).** `_new_run_dir` in `pipeline.py` appends the suffix;
   `streaming_pipeline.py` already appends `_stream` and gains the summary
   key. The frontend's discovery-by-diff is unaffected. Alternative: a
   `mode.json` file — rejected; the run summary already exists in both
   pipelines.

5. **Frontend: mode combo drives a per-mode control map.** `LaunchRequest`
   gains `mode: "batch"|"stream"|"download"` (replacing `stream: bool`),
   `target_language: str | None`, and keeps `input`, `language` (relabeled
   "Transcription language"), `roster`. `server.py` builds argv from the
   mode table, omitting inapplicable flags defensively; `app.js` toggles
   control visibility on combo change and never sends hidden values.

6. **STT language hint keeps flag `--language`** (batch + stream only), UI
   label clarifies it hints the transcriber. No rename: the config and
   README already use it consistently for STT.

## Risks / Trade-offs

- [Breaking CLI change] README examples and any user scripts break → README
  updated in the same change; single-user local tool, no deprecation window.
- [Local LLM ignores target-language instruction] summary comes out in the
  transcript language anyway → accepted: the instruction is best-effort; no
  detection or retry in this change.
- [`_batch` suffix changes run-dir names] anything parsing run names strictly
  → nothing in-repo parses names (frontend diffs directories); old runs keep
  their existing names untouched.
- [Stream mode still ignores input silently at config level] now rejected at
  the CLI boundary, so no residual risk.

## Migration Plan

Single deployment step (local tool): update README option table and
examples, remove `--stream`/`--download-only` references. Rollback is
reverting the change; no data migration — existing run directories keep
their names.

## Open Questions

- Whether `output.target_language` deserves a config-level default (decided
  CLI-only for now; add config fallback only if per-run override proves
  annoying).