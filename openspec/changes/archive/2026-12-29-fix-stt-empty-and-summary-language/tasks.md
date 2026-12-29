# Tasks

## 1. STT engines report the language used

- [x] 1.1 In `src/voice_knowledge_lab/stt.py`, set `metadata["language_used"]` on every `BatchSttResult` both engines return: TinyASR reports the forced language (including on zero-segment results), faster-whisper reports the explicitly passed language when given, else `info.language` (keep `detected_language` unchanged). Verify with new/updated cases in `tests/test_stt_engines.py` covering forced-language, auto-detect, and empty-result metadata.

## 2. Schema support for language recording and failure context

- [x] 2.1 In `src/voice_knowledge_lab/schemas.py`: add `stt_language: str | None = None` to `PipelineRunOutput`, relax `summary` to `str | None` (success paths still populate it), and add optional `details: dict | None = None` to `PipelineStepError`. Verify with updated cases in `tests/test_schemas.py` (defaults, serialization round-trip, `details` passthrough).

## 3. Pipeline fails fast on empty STT and records the language

- [x] 3.1 In `src/voice_knowledge_lab/pipeline.py`, after `stt.transcribe(...)`, raise `PipelineStepError("stt", run_dir=..., cause=...)` with `details={"engine": stt.name, "language": ...}` and a message naming step, engine, and language when `stt_res.segments` is empty; do not proceed to diarization/cleaning/summarization. Verify with a new test in `tests/test_pipeline_smoke.py` (stub engine returning zero segments → run fails, no `03_summary.md`).
- [x] 3.2 On that failure path, write a partial `run_summary.json` (`summary: null`, empty turn lists, `stt_engine`, `stt_language`, timings) and on success populate `stt_language` from the STT metadata (`language_used`, falling back to `detected_language`). Verify in the same smoke test that failure records the language and a successful run records it in `run_summary.json`.

## 4. Summarizer verifiable target-language directive

- [x] 4.1 In `src/voice_knowledge_lab/summarizer.py`, strengthen `_language_instruction()` to name the full target language (code→name table with raw-code fallback) and explicitly prohibit English when the target is not English. Verify with directive-content assertions in `tests/test_transcript_chunking.py`.
- [x] 4.2 Add a stopword-based language check on the final summary response with at most one retry using a strengthened directive; on retry exhaustion raise `PipelineStepError("summarizer", ...)` naming the target language; skip check/retry for unknown target codes; record `language_check` and `language_retries` in step metadata. Verify with `tests/test_transcript_chunking.py` cases: first response wrong language then correct (retry succeeds), all responses wrong (fails with target language named), unknown code (no check).

## 5. Integration verification

- [x] 5.1 Run the full test suite (`pytest`) and confirm no regressions in existing pipeline, STT, and summarizer tests; confirm the new empty-STT failure path and language recording work together end-to-end in `tests/test_pipeline_smoke.py`.

## Workflow follow-up

- Review the change artifacts, then ask to apply the change.
- Archive the change once implementation is complete and verified.