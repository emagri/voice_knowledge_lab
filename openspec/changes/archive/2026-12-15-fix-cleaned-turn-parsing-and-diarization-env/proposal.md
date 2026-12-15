# Proposal

## Why

Two runs of the same 12.5-minute Italian radio recording (`data/runs/20261215_090102` and `20261215_124914`) produced `02_cleaned_turns.json` containing the literal text `"0"` and a meaningless summary, while the same recording processed on Dec 14 with diarization enabled produced 46–63 properly cleaned turns. The failure was reproduced deterministically against the live LLM server and traced to two independent root causes:

1. **Cleaning silently discards model output.** With diarization off/unavailable, continuous audio collapses into a single oversized turn (3.89s→746.36s, 11,880 chars). Its cleaning call is prompted with the turn numbered `[0]`; the small local model echoes that format (`[0] <cleaned text>`) instead of returning a JSON array. The parser's bracket regex extracts `[0]`, coerces it to `["0"]`, and the index-repair step accepts `"0"` as a valid cleaned string — 11.9k chars of correct cleaning are thrown away and the summarizer receives `"0"`.
2. **The diarization extra is silently stripped by environment re-syncs.** torch/pyannote worked until Dec 15 02:20 (three successful diarized runs); a plain `uv sync` at ~02:48 removed them (uv's sync is exact; verified on uv 0.13.7), so the 12:49 run degraded with `No module named 'torch'`. The README's one-time `uv sync --extra diarization` does not survive a later bare `uv sync`.

## What Changes

- **Batch cleaner rejects implausible cleaning output.** `parse_json_array` accepts only string array items (a response that parses to numbers, e.g. `[0]`, is not a cleaning result); `repair_against_input` keeps the raw turn text whenever the model response cannot yield a plausible cleaned string for a turn, and records the anomaly in step metadata. Cleaning degradation becomes "keep raw text + flag" instead of silent data loss.
- **Batch cleaner prompt no longer collides with JSON syntax.** The numbered-turns prompt format is changed (or a recovery parser for the echoed numbered format is added — design decides) so a model echoing the numbering cannot masquerade as a valid JSON-array response.
- **Turn length is bounded.** An oversized turn is split at an internal boundary so a 12-minute continuous recording does not become a single turn even when speaker detection is disabled or unavailable.
- **Docs: diarization setup is re-sync safe.** README recommends `uv run --extra diarization ...` for runs and documents that a bare `uv sync` removes the optional extra.

## Capabilities

### New Capabilities

(none)

### Modified Capabilities

- `batch-pipeline`: cleaning SHALL NOT replace turn text with implausible content; when a cleaning response cannot be parsed into plausible cleaned strings, the raw turn text is kept and the anomaly is recorded in the step/run metadata.
- `speaker-turns`: turn segmentation SHALL bound turn length, so continuous audio with no long silences still produces multiple turns when speaker detection is disabled.

## Impact

- Code: `src/voice_knowledge_lab/cleaner.py` (`parse_json_array`, `repair_against_input`, `build_turn_prompts`), `src/voice_knowledge_lab/turns.py` and/or `pipeline.py` (turn-length bound), `README.md`.
- Tests: `tests/test_cleaner_turns.py`, `tests/test_transcript_chunking.py`, `tests/test_turns.py`.
- No dependency changes. Run artifact formats are unchanged; a new metadata flag appears in run summaries for flagged cleaning anomalies.
- Out of scope: the diarizer itself (degradation on unavailable dependencies already behaves as specced and worked as designed), the streaming pipeline, LLM server configuration.