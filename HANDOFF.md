# Handoff: `add-live-stream-ingestion-pipeline` (sections 1–5 done)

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

Tests: 34 passing — `tests/test_models.py`, `test_audio_source.py`, `test_chunker.py`, `test_incremental_stt.py`, `test_incremental_cleaning.py`. STT/LLM are faked in unit tests (interface-shaped stubs); real-model coverage comes in 7.x.

## What remains (sections 6–7)

- **6.1** worker threads + bounded `queue.Queue`s (capture → chunker → STT → cleaner) in `streaming_pipeline.py` (currently a stub)
- **6.2** degrade backpressure: raw never dropped, cleaning best-effort (spilled chunks → `drain_pending`)
- **6.3** per-stage lag watermarks + metrics (`pipeline.metrics_interval_seconds`)
- **6.4** graceful shutdown (EOS or Ctrl-C) preserving processed data
- **6.5** CLI flag/subcommand for streaming (`cli.py` + `pyproject.toml` script entry)
- **7.1** e2e streaming run on the sample → raw + cleaned transcript under `data/runs/`
- **7.2** batch path (`pipeline.py`) still works unchanged
- **7.3** record throughput vs real time from the e2e run

Design constraints (see `openspec/changes/.../design.md`): threaded producer/consumer, **not** asyncio; append-only logs; bounded per-chunk LLM context; non-goals include mic capture, sub-second STT, multi-stream.