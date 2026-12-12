# Tasks

## 1. Bounded LLM client (llm_client.py)

- [ ] 1.1 Replace the float `max_tokens` (`len//3 * 1.3`) with an integer budget `min(int(estimated_input_tokens * 1.3), cap)` where `cap` comes from new config `llm.max_tokens_cap` (default 4096). Verify: unit test asserts the request payload carries an integer `max_tokens` equal to the cap for a huge input and to the scaled estimate for a small input.
- [ ] 1.2 Add per-step `enable_thinking` option (default `false`) passed into `chat_template_kwargs`, plus post-response verification: if `reasoning_content` is non-empty, strip it from content and record `"reasoning_content_unexpected": true` in `StepResult.metadata`. Verify: unit tests with a mocked response (with and without reasoning content) asserting content stripping and metadata flag.
- [ ] 1.3 Support per-step timeout override (`llm.steps.<step>.timeout_seconds`) and raise the default `llm.timeout_seconds` to 600. Verify: unit test that a step config override reaches the httpx client timeout.

## 2. Transcript chunking

- [ ] 2.1 Add a sentence-boundary transcript chunker module: split text into chunks of at most `max_chunk_tokens` (chars/3 estimate, default 2000) at sentence boundaries, with an optional carried context window of N preceding sentences. Verify: unit tests covering short text (single chunk), long text (multiple chunks at sentence boundaries, no mid-sentence cuts), and empty text.
- [ ] 2.2 Wire the chunker into `TranscriptCleaner`: clean each chunk with its own LLM call, carrying the bounded window of prior cleaned text, and concatenate results. Verify: unit test with a mocked client asserting one call per chunk for a long transcript and exactly one call for a short one, and that chunk calls include the context window.
- [ ] 2.3 Wire the chunker into `TextSummarizer`: if the cleaned text fits the single-call budget, summarize in one call; otherwise map-reduce (chunk summaries, then reduce) — keep both paths behind the same `summarize()` interface. Verify: unit tests for the single-call and map-reduce paths with a mocked client.

## 3. Incremental persistence and failure reporting (pipeline.py, cli.py)

- [ ] 3.1 Create the run directory at the start of `run_first_three_steps` and write `01_raw_transcript.txt` immediately after STT, `02_cleaned_text.txt` after cleaning, `03_summary.md` and `run_summary.json` after their steps. Verify: integration test with a failing cleaning step asserting the run dir exists and contains only the raw transcript; success path writes all four files.
- [ ] 3.2 Add `PipelineStepError` carrying step name, chunk index (when chunked), and run dir path; wrap step execution so failures are annotated. Verify: unit test asserting the exception fields for a mid-chunk cleaning failure.
- [ ] 3.3 Update `cli.py` to catch `PipelineStepError`, print the failing step/chunk and the partial-artifact location, and exit non-zero. Verify: CLI-level test (or manual run with a forced failure) showing the error message and non-zero exit.

## 4. Config and documentation

- [ ] 4.1 Add the new optional keys to `config/pipeline.yaml` (`llm.max_tokens_cap`, per-step `enable_thinking`/`timeout_seconds`, chunking `max_chunk_tokens`/`context_window_sentences`) with defaults matching the design, keeping existing keys untouched. Verify: `load_config` on the updated file parses and defaults resolve; existing short-file run still behaves as before (one call per step).
- [ ] 4.2 Update README/TREE documentation for the batch pipeline behavior (incremental artifacts, chunking, thinking control). Verify: docs describe the new config keys and the partial-run behavior.

## 5. Integration verification

- [ ] 5.1 End-to-end run on a long recording (the ~30-minute astronomy log or a synthetic long transcript): confirm all artifacts are written, cleaning completes chunk-by-chunk without timeout, and step metadata shows thinking disabled with no unexpected reasoning content. Verify: run dir contents + `run_summary.json` timings for a completed long-file run.

## Workflow follow-up

- Archive this change with the openspec archive workflow once implemented and verified.
