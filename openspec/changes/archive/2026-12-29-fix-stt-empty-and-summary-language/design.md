# Design

## Context

See proposal.md - Why. Current state of the relevant code:

- `pipeline.py` runs STT (`stt.transcribe(audio_path, language=language)`),
  then proceeds unconditionally to diarization, turn formation, cleaning, and
  summarization even when `stt_res.segments` is empty.
- `BatchSttResult.metadata` already carries `detected_language`
  (`stt.py`): TinyASR always sets it to the forced language; faster-whisper
  sets it to `None` when a language is forced and to the engine-detected
  language otherwise. This key conflates "detected" with "used".
- `PipelineRunOutput` (schemas.py) records `stt_engine` but no transcription
  language; `run_summary.json` is written only on full success.
- `TextSummarizer._language_instruction()` appends a one-liner
  ("Write the summary in {code}.") to the system prompt; nothing verifies the
  response language, and the local small model ignores the weak directive.
- `PipelineStepError` carries `step_name`, `run_dir`, `chunk_index`, `cause`;
  there is no field for engine or language context.

## Goals / Non-Goals

**Goals:**
- A single, unambiguous "language used" concept flows from engines → pipeline
  → run outputs and error messages.
- Zero-segment STT results fail fast at the STT step with a diagnosable error.
- The summarizer's language compliance is checkable and recoverable within a
  bounded number of LLM calls.

**Non-Goals:**
- No change to TinyASR's one-language-per-run behavior or faster-whisper's
  detection behavior.
- No new external dependency for language detection (no langdetect etc.).
- No changes to incremental/streaming pipelines in this change.

## Decisions

### D1: Empty segments always fail the run at the STT step

In `pipeline.py`, immediately after `stt.transcribe(...)`, if
`stt_res.segments` is empty, raise `PipelineStepError("stt", run_dir=...,
cause=...)` with a message naming the step, engine (`stt.name`) and the
language used. We deliberately do NOT distinguish "wrong language" from
"genuinely silent audio": both are indistinguishable from zero segments, and
the spec makes both outcomes explicit failures. No pre-check of audio
duration is added — an empty-audio edge case is already covered by the same
error path.

*Alternative considered:* warn-and-continue. Rejected — it reproduces the
invisible-failure bug this change exists to fix.

### D2: One normalized metadata key, `language_used`, on `BatchSttResult`

Add `metadata["language_used"]` to both engines:
- TinyASR: the forced language it transcribed in (already known at result
  time, including when segments are empty).
- faster-whisper: the requested/forced language when one was passed;
  otherwise the engine's detected language from `info.language`.

Keep the existing `detected_language` key untouched for backward
compatibility; the pipeline reads `language_used` with a fallback to
`detected_language` for older results.

*Alternative considered:* rename `detected_language`. Rejected — it would
break existing tests/consumers for no functional gain.

### D3: `PipelineRunOutput.stt_language` and a partial run summary on STT failure

Add `stt_language: str | None = None` to `PipelineRunOutput` (schemas.py);
populated in `pipeline.py` from the STT metadata. To satisfy the spec
scenario "run completes **or fails** after transcription → the run summary
records that language", relax `PipelineRunOutput.summary` to `str | None`
and write a partial `run_summary.json` (with `summary: null`, empty turn
lists, `stt_engine`, `stt_language`, timings) on the STT failure path. The
`03_summary.md` artifact is never produced on this path, per spec.

*Alternative considered:* error message only. Rejected — the spec requires
the language in the run summary after transcription failure.

### D4: `PipelineStepError` gains `details: dict | None`

Add an optional `details` mapping so the STT error can carry `engine` and
`language` structurally (in addition to naming them in the message). Keeps
the existing constructor signature backward compatible.

### D5: Summarizer language check via a small built-in stopword heuristic

- Map language code → full name (small table: en, it, fr, es, de, pt, ...;
  fall back to the raw code) and build the directive as: full language name,
  explicit prohibition of English when the target is not English, keep quoted
  transcript in original language.
- After the final `_call`, check the response for target-language stopword
  presence (word-boundary, case-insensitive, small per-language list built
  in). If the check fails, retry once with a strengthened directive. On the
  retry also failing, raise `PipelineStepError("summarizer", ...)` naming
  the target language (the pipeline already wraps summarizer errors).
- Unknown target language (not in the stopword table): skip the check and
  never retry — bounded behavior must not regress for exotic codes.
- Retry budget: at most 1 retry per summarization call site (final summary),
  so the worst case adds one LLM call. Metadata records
  `language_check: ok|failed|skipped` and `language_retries`.

Apply the check only to the final summary call (map/reduce partials feed the
final call, which is what users read), keeping the call budget bounded.

*Alternatives considered:* langdetect dependency (rejected — new dependency,
overkill for a heuristic gate); LLM-based self-check (rejected — extra call
per run and the local model is the unreliable party).

## Risks / Trade-offs

- [Stopword heuristic false negatives on short summaries] → Only one retry,
  and failure is a hard error with partial artifacts, not silent wrong output;
  metadata records the outcome so it is diagnosable.
- [faster-whisper forced-language `info.language` may report the detected
  language, not the forced one] → When a language is passed explicitly we
  record the passed value, never `info.language`.
- [`summary: str | None` schema relaxation affects consumers of
  `run_summary.json`] → Field stays optional-additive; only failure-path
  writes carry `null`, success writes always populate it. Existing readers
  already handle missing/extra fields via the permissive `steps` dict.
- [Retry adds one LLM call on non-compliant runs] → Bounded to 1; bounded-call
  budgets in the spec are preserved.

## Migration Plan

Pure code change plus schema additions with defaults; no data migration.
Rollback = revert the commit.

## Open Questions

None — all decisions above are settled and reflected in the spec deltas.