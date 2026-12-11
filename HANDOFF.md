# Handoff: `add-live-stream-ingestion-pipeline` (all sections done)

Resume in a new session with:

> Implement the pending tasks of the OpenSpec change `add-live-stream-ingestion-pipeline` (sections 6 and 7) in this repo.

State: **21/29 tasks complete** (`openspec instructions apply --change add-live-stream-ingestion-pipeline --json` recomputes it).

## Environment quirks

- **No pytest.** Tests are stdlib `unittest`. Run:
  `PYTHONPATH=src .venv/bin/python -m unittest tests.test_<name>`
- LLM server must be running for e2e/cleaning tests: `http://localhost:9091/v1`, model `Qwen3.5-4B` (llama.cpp, see `config/pipeline.yaml`).
- `ffmpeg`/`ffprobe` NOT on PATH — decoding goes through the `av` Python package (v18.1.1).
- faster-whisper `small` model is local at `/mnt/LLMs/models/faster-whisper-small` (CPU/int8).
- E2E sample: `data/samples/Patrimoniale.mp3` (~118 s; a real-time replay run takes ~2 min).

## What was built (sections 1–5)

- `config/pipeline.yaml` — added `source:`, `chunking:`, `pipeline:` sections (existing `stt:`, `llm:`, `output:` untouched).
- `src/voice_knowledge_lab/models.py` — pydantic `AudioChunk` (samples excluded from serialization), `TranscriptSegment`, `CleanedSegment`.
- `src/voice_knowledge_lab/audio_source.py` — `AudioSource` interface, `FileReplaySource` (real-time pacing, `realtime=False` for fast tests), `NetworkStreamSource`, `build_source(cfg)` factory, `AudioSourceError`. av EOF treated as end-of-stream, not error.
- `src/voice_knowledge_lab/chunker.py` — `AudioChunker`/`ChunkerConfig`: pause-boundary emission (RMS threshold), 30 s max cap, 0.5 s overlap carryover between consecutive chunks, no dropped frames, start/end time metadata. Chunk ends at the current buffer position when a pause is detected (includes feed lookahead — don't assert exact silence-start boundaries, see tests).
- `src/voice_knowledge_lab/incremental_stt.py` — `IncrementalTranscriber` (faster-whisper, `vad_filter=True`), append-only `raw_transcript.jsonl`, `resume_from_log()` → `(last_chunk_index, last_end_seconds)`, overlap-duplicate suppression.
- `src/voice_knowledge_lab/incremental_cleaning.py` — `IncrementalCleaner` (bounded context: last 3 cleaned sentences + 2000-char hard cap), append-only `cleaned_transcript.jsonl`, `drain_pending()` for EOS finalization, `write_cleaned_transcript()`.

Tests: 41 passing (34 sections 1–5 + 7 streaming) — `PYTHONPATH=src .venv/bin/python -m unittest tests.test_<name>` for each of `test_models.py`, `test_audio_source.py`, `test_chunker.py`, `test_incremental_stt.py`, `test_incremental_cleaning.py`, `test_streaming_pipeline.py`. STT/LLM are faked in unit tests (interface-shaped stubs); real-model coverage came from the e2e runs above.

## What was built (sections 6–7)

- `src/voice_knowledge_lab/streaming_pipeline.py` — `StreamingPipeline`: worker threads (capture → chunker → STT → cleaner) connected by bounded `queue.Queue`s, sentinel propagation for EOS, graceful `stop()` (blocked puts abort in 0.05 s ticks, queues drain fully, Ctrl-C handled inside `run()`). Degrade backpressure: raw transcript never dropped; full clean queue spills to an ordered FIFO drained after EOS (`clean_spill_high_water` tracked). Per-stage lag watermarks sampled to `lag_metrics.jsonl`; `stream_summary.json` captures errors + final lag. `run_streaming_pipeline(...)` accepts injected source/STT/LLM for testing.
- `src/voice_knowledge_lab/cli.py` — `--stream` flag runs the streaming pipeline (batch path unchanged; `audio` now optional).
- `tests/test_streaming_pipeline.py` — 7 integration tests with fake source/STT/LLM: end-to-end frame flow, spill-without-loss under a gated cleaner, lag samples during a run, graceful interrupt, source-error propagation, CLI routing.

## E2E verification results (7.1–7.3)

- **Streaming e2e** (`data/runs/20261211_184040_stream/`): `FileReplaySource` on `Patrimoniale.mp3` — stream time 126 s, wall clock 128.6 s (capture real-time-bound, only ~2.6 s total processing overhead). 17 raw segments (0→113.9 s) → 9 cleaned chunks; cleaned covers every transcribed chunk; no errors.
- **Lag vs real time** (design D9 assumption: STT ~7x headroom, cleaning keeps pace, limiter is jitter/bursts): chunker lag 0.00 s throughout; STT lag chunk-level only, max 19.96 s / mean 7.86 s, always caught up between samples (no cumulative backlog, queue never filled); cleaner lag bounded, max 29.99 s / mean 16.5 s, drained to 11.1 s at EOS; spill high-water 0 → degrade policy never needed on this box. Consistent with D9.
- **Batch regression** (`data/runs/20261211_191626/`): `voice-knowledge-lab data/samples/Patrimoniale.mp3` unchanged — STT 24.2 s (~4.7x real time on this box), cleaner 54.1 s, summarizer 17.1 s, summary produced.
- Note: llama-server on `:9091` serves `Qwen2.5-1.5B-Instruct-Q4_K_M`; config requests `Qwen3.5-4B` and llama.cpp's name tolerance makes this work (intentionally left as-is).

Design constraints (see `openspec/changes/.../design.md`): threaded producer/consumer, **not** asyncio; append-only logs; bounded per-chunk LLM context; non-goals include mic capture, sub-second STT, multi-stream.