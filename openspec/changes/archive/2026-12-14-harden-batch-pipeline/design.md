# Design

## Context

The batch pipeline (`src/voice_knowledge_lab/pipeline.py::run_first_three_steps`) runs STT → clean → summarize on a whole audio file, then writes all artifacts at the end. Measured constraints on the target machine:

- The llama.cpp server (`http://localhost:9091/v1`) generates at ~10 tokens/sec for `Qwen3.5-4B` (measured `predicted_per_second`), prompt processing ~60-75 tokens/sec.
- A ~30-minute recording produces a transcript far beyond what one call can generate within the 120s `timeout_seconds` (`httpx.ReadTimeout`).
- `llm_client.py` sends `"max_tokens": len(user_prompt)//3 * 1.3` — a float, unbounded, and it scales with input length, so long inputs request enormous generations.
- `chat_template_kwargs: {"enable_thinking": false}` is already sent and honored by the server for the configured model; the summarizer is equally exposed if a thinking-capable model is configured.
- The streaming pipeline (`streaming_pipeline.py`, `incremental_cleaning.py`) already solves the same problem for live audio with chunking + bounded context windows; the batch path has none of this.

## Goals / Non-Goals

**Goals:**
- A 30-minute recording completes (or fails with preserved partial artifacts) instead of dying silently with no logs.
- Every LLM call has a predictable, bounded generation budget so timeouts are rare and failures are cheap.
- Thinking stays off for cleaning/summarization, explicitly and verifiably.

**Non-Goals:**
- Changing the streaming pipeline's behavior or specs.
- Parallelizing LLM calls (server is effectively single-model; keep sequential).
- Re-implementing audio-level chunking (the batch path chunks the *transcript*, not the audio; faster-whisper handles whole files fine).
- Retries with backoff (out of scope; failure reporting is enough for now).

## Decisions

### 1. Chunk the transcript, not the audio
The batch STT step transcribes the whole file in one pass (fast enough on CPU for 30 min). The bottleneck is LLM generation, so chunking happens on text between STT and the LLM steps.
- *Alternative considered*: reuse the streaming audio chunker for the batch path — rejected: it changes STT semantics, adds complexity, and doesn't address the summarizer step.
- *Correction (found during 5.1 verification)*: "one pass" is still true, but faster-whisper's whole-file VAD path does **not** handle long dynamic recordings correctly — it silently drops quiet content (see decision 8 and `stt-preamble-loss-diagnosis.md`). The STT step now slices the audio internally; the design choice "chunk the transcript, not the audio" otherwise stands.

### 2. Sentence-boundary chunking with a carried context window
Split the transcript into chunks of at most `max_chunk_tokens` (estimated as chars/3, consistent with the existing heuristic) at sentence boundaries; prepend the last N cleaned sentences of the previous chunk as context (mirrors `pipeline.cleaner.context_window_sentences` in the streaming config). Reuse the same config key names where possible.
- *Alternative considered*: fixed character windows — rejected: cuts mid-sentence and corrupts boundaries, which the spec explicitly forbids.

### 3. Token budget: integer estimate with a hard cap
`max_tokens = min(int(estimated_input_tokens * 1.3), llm.max_tokens_cap)` with `max_tokens_cap` defaulting to e.g. 4096. Integer by construction. The cap also bounds worst-case generation time (~7 min at 10 tok/s), which combined with per-step timeouts makes failure modes predictable.
- *Alternative considered*: server-side `n_predict` — no: keep the client-side OpenAI-compatible payload as-is.

### 4. Thinking control: per-step config, default off, verify on response
Add `enable_thinking` (default `false`) under each `llm.steps.<step>` config entry, passed through to `chat_template_kwargs`. After the response, if `message.reasoning_content` is non-empty, record `"reasoning_content_unexpected": true` in step metadata and strip it from content. This makes a model/server that ignores the flag observable instead of silent.
- *Alternative considered*: rely on `-no-thinking` model aliases only — rejected: config-only control works with any model and the verification catches misconfiguration.

### 5. Incremental writes inside `run_first_three_steps`
Create the run dir at function start; write `01_raw_transcript.txt` immediately after STT, `02_cleaned_text.txt` after cleaning, `03_summary.md` and `run_summary.json` after their steps. Write via plain `write_text` (files are small). On exception, let it propagate but wrap in the CLI with step/chunk context (see 6).
- *Alternative considered*: a journal/state file for resumption — rejected for now (no resume requirement in spec); the run dir + partial artifacts are enough.

### 6. Error reporting with partial-run context
`run_first_three_steps` raises a domain error (or annotates the exception) carrying step name, chunk index, and run dir path; `cli.py` catches it, prints the partial-artifact location, and exits non-zero. Keep it simple: no new exception hierarchy beyond one `PipelineStepError`.

### 7. Timeouts
Keep `llm.timeout_seconds` global but re-size the default to 600s; with chunked calls the per-call generation is bounded by the token cap, so a generous timeout is safe. Per-step override (`llm.steps.<step>.timeout_seconds`) is a cheap addition.

### 8. Slice-based batch STT (added during 5.1 verification)
Task 5.1's end-to-end run exposed a silent STT defect: faster-whisper's `vad_filter=True` path concatenates all detected speech into one array and normalizes its log-mel spectrogram against the **global** max, so quiet passages (e.g. a 21s preamble) are distorted against loud passages minutes later and dropped by the decoder without any error. Full analysis, evidence, and ruled-out alternatives (including faster-whisper's `BatchedInferencePipeline`, which fixes the preamble but loses soft-spoken outros): see `stt-preamble-loss-diagnosis.md`.

Fix: `SpeechToTextEngine.transcribe` decodes the file once, then transcribes it in slices (`stt.slice_seconds`, default 180s) cut at VAD silence gaps near the target boundaries (±8s search, exact-target fallback). Each slice is an independent `transcribe` call, so normalization is local to the slice (the original per-window Whisper behavior), the gentle per-slice VAD (`min_silence_duration_ms=2000`) and temperature fallback are preserved, and cutting inside silences avoids any overlap/dedup machinery. Short files (< one slice) behave exactly as before; the streaming pipeline is untouched (it transcribes ≤30s chunks independently via the raw model).
- *Alternative considered*: switch to `BatchedInferencePipeline` — rejected: verified to lose the first half of the file's outro (aggressive `min_silence_duration_ms=160` VAD trims soft speech).

## Risks / Trade-offs

- [Chunked cleaning loses global coherence] → Mitigated by the carried context window (same approach the streaming pipeline already uses and its spec accepts); summarizer gets the full cleaned text only if it fits the cap, otherwise it chunk-summarizes then reduces — decided at implementation via the same sentence chunker.
- [Concatenated chunks may contain seam artifacts] → Spec requires boundary preservation; tests will cover sentence-boundary splitting.
- [Chars/3 token estimate is rough for Italian] → Acceptable: it only sizes budgets, and the cap bounds worst case; same heuristic as current code.
- [Run dirs now created on failure] → Slightly more empty-ish dirs on failure, but they contain the partial artifacts by design; acceptable.
- [Model alias without a thinking-aware chat template] → Verification in step metadata surfaces it; no silent latency.

## Migration Plan

No deployment steps; single-repo change. Rollback = revert the commit. Config keys are additive with defaults preserving behavior for short files (single call, thinking off as today).

## Open Questions

- Exact default for `max_chunk_tokens` and the cap (start: 2000 tokens per chunk, 4096 cap) — tune during implementation against the 30-minute test file; does not change the specs or task breakdown.
