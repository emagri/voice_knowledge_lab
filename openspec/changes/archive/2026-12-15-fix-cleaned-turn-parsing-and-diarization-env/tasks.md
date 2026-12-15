# Tasks

## 1. Cleaner hardening (batch-pipeline: degradation + recovery)

- [x] 1.1 Make `parse_json_array` accept only lists whose items are all strings (no `str()` coercion of numbers); add unit tests in `tests/test_cleaner_turns.py` covering `[0]`, `[0, "text"]`, and valid string arrays — verify the numeric-only cases parse as unparseable
- [x] 1.2 Add the per-turn plausibility guard to `repair_against_input` (reject numeric-only strings; reject candidates shorter than `max(20 chars, 10% of raw length)` when the raw turn is ≥ 200 chars, keeping raw text instead); add unit tests covering a short numeric result, a drastically short string on a long turn, and a legitimately short result on a short turn — verify rejection keeps raw text
- [x] 1.3 Implement numbered-echo recovery in the cleaning path (line-anchored markers matching the prompt numbering, ascending from 0; inconsistent structures fall through to raw-text fallback); wire the flagged/rejected counts into step metadata (`implausible_cleaned_turns`) surfaced in `run_summary.json`; add unit tests for a well-formed echo (salvaged) and an inconsistent echo (fallback + flag)

## 2. Turn-duration bound (speaker-turns: bounded turns)

- [x] 2.1 Add `turns.max_turn_duration_seconds` (default 120) to `iter_turns`/`build_turns`: start a new turn when the next segment would push past the cap, split at the last segment boundary within the cap, single oversized segments stay whole; plumb the config value through `pipeline.py`; add the documented key to `config/pipeline.yaml` and `config/pipeline_diarization.yaml`; add unit tests in `tests/test_turns.py` for the three spec scenarios (continuous audio splits, cap applies with detection on, oversized single segment not split)

## 3. Documentation (diarization env footgun)

- [x] 3.1 Update README diarization section: run commands use `uv run --extra diarization ...`, add a warning that a bare `uv sync` is an exact sync and removes the optional extra; verify every command shown in the section runs as written against this machine's uv

## 4. Integration verification

- [x] 4.1 Replay the exact failing call (the `20261215_090102` raw turn through the updated cleaner against the live `Qwen3.5-4B`) and verify the result is recovered cleaned text or raw-text fallback with a metadata flag — never `"0"`; run the full unittest suite (`PYTHONPATH=src .venv/bin/python -m unittest` per test module) and confirm `openspec validate --strict` passes for this change