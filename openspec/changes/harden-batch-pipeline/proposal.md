# Proposal

## Why

Running the batch pipeline on a ~30-minute recording fails with an `httpx.ReadTimeout` in the cleaning step, and because the batch pipeline only writes run artifacts after *all* steps succeed, the completed transcription is lost too — the run leaves no logs at all. Root causes: (1) the entire transcript is sent to the LLM in one call, and at the server's measured ~10 tokens/sec generation rate a 30-minute transcript can never finish within the 120s timeout; (2) `max_tokens` is an unbounded float derived from input length; (3) artifacts are written only at the end of the run; (4) thinking mode is disabled by a hardcoded flag with no per-step control or verification, risking silent reasoning-token latency on models that ignore it.

## What Changes

- **Incremental artifact persistence**: the batch pipeline creates the run directory up front and writes each artifact (raw transcript, cleaned text, summary, run summary) as soon as its step completes, so a later failure never destroys earlier work.
- **Transcript chunking for LLM steps**: long transcripts are split into bounded chunks (with overlap/context window) before cleaning and summarization, so every LLM call stays within a predictable generation budget instead of one unbounded call.
- **Bounded, integer `max_tokens`**: the LLM client computes an integer token budget per call with a configurable cap, instead of `len(prompt)//3 * 1.3` as an unbounded float.
- **Explicit thinking control**: `enable_thinking` becomes an explicit per-step option (default: off) for cleaning and summarization, and the client verifies the server honored it (no reasoning content in the response) and records it in step metadata.
- **Per-step timeout configuration**: timeouts remain configurable, with defaults sized for chunked calls; a failed step reports which step and chunk failed, and partial artifacts are preserved.

## Capabilities

### New Capabilities
- `batch-pipeline`: Behavior of the file-in, file-out batch pipeline (STT → clean → summarize): incremental artifact persistence, chunked LLM processing of long transcripts, and bounded LLM call constraints (thinking control, token budget, timeouts).

### Modified Capabilities

None. The streaming pipeline capabilities (`streaming-pipeline`, `incremental-cleaning`, etc.) keep their current requirements; the LLM-client changes are implementation-level and do not alter any existing spec-level behavior.

## Impact

- **Code**: `src/voice_knowledge_lab/pipeline.py` (batch orchestration, incremental writes), `src/voice_knowledge_lab/llm_client.py` (max_tokens, thinking control, timeout handling), `src/voice_knowledge_lab/cleaner.py` and `summarizer.py` (chunked processing), `src/voice_knowledge_lab/cli.py` (error reporting on partial runs).
- **Config**: `config/pipeline.yaml` — new optional keys under `llm` (e.g. per-step `enable_thinking`, `max_tokens` cap, chunking parameters). Existing keys keep their meaning; defaults preserve current behavior for short files.
- **Output layout**: run directories are created at run start; artifact files appear progressively. `run_summary.json` may be absent on failed runs (partial artifacts still present).
- **No breaking changes** to the streaming pipeline or to the CLI interface.
