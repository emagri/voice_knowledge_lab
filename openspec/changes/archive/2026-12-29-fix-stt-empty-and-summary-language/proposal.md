# Proposal

## Why

Two bugs were reproduced against the local LLM and TinyASR engines:

1. **Summaries are generated in English even when a target language
   (e.g. `it`) is set.** The summarizer sends only a weak one-line directive
   ("Write the summary in it.") that the local small model ignores; the
   `batch-pipeline` requirement "Summary produced in the target language" is
   therefore not honored in practice.
2. **A TinyASR run on English audio with the default `it` language produced
   an empty transcript silently.** TinyASR forces one language per run (no
   auto-detection); transcribing English audio as `it` yields zero segments,
   and the batch pipeline continues to diarization, cleaning, and summarization
   with zero turns, writing a run whose summary says "The provided text is
   empty". The failure is invisible: the requested language is not recorded in
   the run summary and no warning is raised.

## What Changes

- **STT empty-result handling (batch pipeline):** when the STT step produces
  zero transcript segments for a non-empty audio input, the pipeline SHALL
  fail the run with a clear error identifying the step, the STT engine, and
  the language used, instead of continuing with an empty transcript.
- **STT language recorded in run outputs:** the batch pipeline SHALL record
  the language actually used for transcription (requested or configured, and
  the engine's detection result when the engine auto-detects) in the run
  summary, so wrong-language runs are diagnosable.
- **Summarizer target-language directive strengthened:** the summarization
  prompt SHALL make the target-language requirement explicit and verifiable
  (full language name, explicit prohibition of the default language, and a
  language check with a bounded retry when the response is not in the target
  language). The `batch-pipeline` requirement itself is unchanged; the
  directive mechanics become a spec-level requirement so compliance is
  testable.

Not in scope: changing TinyASR's one-language-per-run, no-auto-detection
behavior (a deliberate design decision in the `stt-engines` spec); changing
faster-whisper behavior.

## Capabilities

### New Capabilities

(none)

### Modified Capabilities

- `batch-pipeline`: add requirements for STT empty-result failure handling,
  recording the transcription language in run outputs, and a verifiable
  target-language summarization directive with bounded retry.
- `stt-engines`: add a requirement that the engine reports the language it
  actually transcribed in (forced vs. detected) so the pipeline can record it;
  existing one-language-per-run behavior is unchanged.

## Impact

- `src/voice_knowledge_lab/pipeline.py`: fail on empty STT segments; record
  transcription language in `run_summary.json` / `PipelineRunOutput`.
- `src/voice_knowledge_lab/schemas.py`: new run-summary field for the STT
  language.
- `src/voice_knowledge_lab/stt.py`: expose the actual transcription language
  (forced or detected) in `BatchSttResult` metadata for both engines.
- `src/voice_knowledge_lab/summarizer.py`: stronger language directive and
  language check with bounded retry.
- Tests: `test_pipeline_smoke.py`, `test_stt_engines.py`,
  `test_transcript_chunking.py` (summarizer directive) plus new coverage for
  the empty-STT failure path.