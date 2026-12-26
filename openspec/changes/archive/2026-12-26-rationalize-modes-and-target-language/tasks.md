# Tasks

## 1. CLI mode surface

- [x] 1.1 Rewrite `cli.py` argument parsing: add `--mode {batch,stream,download}`
  (default `batch`) and `--target-language` (choices `en`, `it`); remove
  `--stream` and `--download-only`; keep `--correct-run`/`--merge` outside
  the mode path. Verify: `python -m voice_knowledge_lab.cli --help` shows
  the new flags and no removed ones; `--mode bogus` exits non-zero.
- [x] 1.2 Implement the per-mode option table and validation in `cli.py`
  (batch: input required, allows `--language`/`--roster`/`--target-language`;
  stream: no input, allows `--language` only; download: URL-only input,
  allows `--output` only; inapplicable options exit non-zero with a clear
  error). Verify: new unit tests in `tests/` cover each mode's accepted and
  rejected combinations (argv-level, no model calls).

## 2. Run naming and mode in outputs

- [x] 2.1 Append `_batch` to the run directory name in `pipeline.py`
  (`_new_run_dir`, keeping the collision suffix) and record `"mode": "batch"`
  in `run_summary.json`. Verify: unit test asserts the directory name and
  summary key.
- [x] 2.2 Record `"mode": "stream"` in `stream_summary.json` in
  `streaming_pipeline.py` (keep `_stream` suffix). Verify: existing
  streaming tests updated/extended assert the key.

## 3. Target language in summarization

- [x] 3.1 Thread `target_language` from CLI → `pipeline.py` → `summarizer.py`;
  append a language instruction to the summarizer system prompts keeping
  quoted transcript text in the original language. Verify: unit test with a
  fake LLM client asserts the instruction reaches the request and the target
  defaults to `en`.

## 4. Frontend

- [x] 4.1 Update `frontend/server.py`
: `LaunchRequest` gains `mode` and
  `target_language` (replacing `stream: bool`); build argv from the mode
  table, omitting inapplicable flags. Verify: frontend unit tests (skipped
  without the extra) cover argv construction per mode.
- [x] 4.2 Update `frontend/static/`: mode combo with the three labels
  ("Process fixed input" / "Process stream" / "Download audio file"),
  per-mode control visibility (input, transcription language, roster, target
  language select EN/IT default EN, output path), relabel language as
  "Transcription language", and send only visible values. Verify: manual
  check — switching modes hides/shows the right controls and a launched run
  uses the selected mode.

## 5. Documentation

- [x] 5.1 Update README: run examples to `--mode` syntax, option table per
  mode, target-language behavior, mode in run summaries and directory names.
  Verify: every README example uses flags that exist after 1.1.

## 6. Integration verification

- [x] 6.1 Run the full unittest suite (`PYTHONPATH=src .venv/bin/python -m
  unittest ...` per module) plus one real batch run and one `--mode
  download` run; confirm the `_batch` suffix, `mode` in summaries, and an
  Italian summary when `--target-language it` is passed.