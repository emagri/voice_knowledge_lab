# Proposal

## Why

The CLI's three ingestion behaviors (batch, streaming, download-only) are
implicit: mutually exclusive flags (`--stream`, `--download-only`) plus a
positional input that is silently ignored in stream mode and options
(`--roster`) that are silently dropped in some modes. The frontend mirrors
this with a checkbox instead of an explicit choice. Separately, output
language is not controllable: transcription language exists only as a raw
STT hint, and the summary is always produced in whatever language the model
defaults to.

## What Changes

- **BREAKING**: Replace `--stream` and `--download-only` with an explicit
  `--mode` flag: `batch` (default), `stream`, or `download`. Each mode
  requires exactly the input it uses and rejects the options that do not
  apply to it (no more silent ignoring).
- `--correct-run`/`--merge` stay outside the mode system: they operate on an
  existing run directory, with no pipeline.
- New `--target-language` option (choices `en`, `it`; default `en`), batch
  mode only. It sets the language of the summary (and, later, of the concept
  graph). Transcription stays in the original language; cleaning stays in the
  original language.
- Run directory naming carries the mode: `<timestamp>_batch`,
  `<timestamp>_stream`; the mode is also recorded in `run_summary.json` /
  `stream_summary.json`. Download mode still creates no run directory.
- Frontend: the launch form gets a mode combo ("Process fixed input" /
  "Process stream" / "Download audio file") that shows and hides the relevant
  controls per mode; the existing language field is relabeled "Transcription
  language"; a "Target language" select (EN/IT, default EN) appears only in
  fixed-input mode.

## Capabilities

### New Capabilities

(none)

### Modified Capabilities

- `frontend-app`: guided launch now presents an explicit mode choice with
  per-mode controls (input, transcription language, roster, target language)
  and invokes the CLI accordingly; target language is offered only for
  fixed-input runs.
- `batch-pipeline`: the run mode is recorded in the run outputs and reflected
  in the run directory name; the summary is produced in the configured target
  language while the transcript keeps its original language.
- `remote-media-ingestion`: the download-only behavior is exposed through the
  new `--mode download` selection instead of the `--download-only` flag
  (**BREAKING** CLI change).

## Impact

- `src/voice_knowledge_lab/cli.py`: flag surface rewritten (`--mode`,
  `--target-language`; `--stream`/`--download-only` removed).
- `src/voice_knowledge_lab/pipeline.py`, `streaming_pipeline.py`: run
  directory naming, `mode` field in run summaries.
- `src/voice_knowledge_lab/summarizer.py`: target-language instruction in the
  summarization prompts.
- `frontend/server.py`, `frontend/static/`: launch request model, mode combo,
  conditional controls.
- `config/pipeline.yaml`: optional `target_language` default.
- Tests: CLI argument handling, summarizer prompt behavior, run naming.
- README: option table and examples updated.