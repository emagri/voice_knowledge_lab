# Design

## Context

See proposal.md — Why. The current pipeline (`pipeline.py`) is a single-threaded batch run: `stt.transcribe()` returns the whole transcript, `cleaner.clean()` and `summarizer.summarize()` each send the full text to the LLM in one call. `audio_io.py` is an empty placeholder. `av` (PyAV/FFmpeg) is already a dependency; `numpy` is present (required by faster-whisper). No microphone-capture library is installed. The reference hardware is a 6-8 core CPU box with a local LLM server (llama.cpp/Ollama) serving a ~4B Q4 model; faster-whisper `small` int8 on CPU runs at roughly 7x real time, while the LLM steps are the slower, variable part.

Constraints that shape this design:
- Live audio arrives at real time and cannot be read ahead; processing must be decoupled from capture.
- The real-time guarantee applies to the **raw transcript**; cleaning and summarization may lag and finish afterwards.
- Long recordings (hours) must not blow up prompt size, so per-chunk work must be bounded.

## Goals / Non-Goals

**Goals:**
- Ingest a live audio stream and produce a raw transcript in near-real time.
- Clean the transcript incrementally with bounded per-chunk LLM work.
- Keep all stages decoupled so a slow stage never stalls capture.
- Make "keeping the pace" observable via per-stage lag metrics.
- Preserve all processed data (append-only logs) for resumability and later reprocessing.

**Non-Goals:**
- Summarization, concept-graph, and hypertext generation (post-processing, separate change).
- Microphone capture (deferred; the source interface leaves room for it).
- True sub-second streaming STT; "near-real-time" means chunk-level latency, not word-level.
- Multi-stream / concurrent sessions; one stream per run.
- Distributed processing; single machine, single process.

## Decisions

### D1. Threaded producer/consumer pipeline (not asyncio)
Each stage runs in its own worker thread, connected by bounded `queue.Queue` objects: capture → chunker → STT → cleaner. faster-whisper is CPU-bound and blocking, and the LLM client is synchronous (`httpx.Client`), so threads with blocking queues are the simplest model that gives decoupling and natural backpressure points.

*Alternative considered:* an asyncio event loop with a thread pool for whisper. More complex, and only worth it for many concurrent streams, which is out of scope. Revisit if that changes.

### D2. Pluggable `AudioSource` interface; network stream first
A common `AudioSource` interface yields PCM frames; concrete adapters are `NetworkStreamSource` (FFmpeg/`av`, handles RTSP/RTP/HTTP and demuxes/decodes to PCM) and `FileReplaySource` (reads a file and emits frames at real-time pace for testing). The interface is chosen so a `MicrophoneSource` can be added later without touching downstream stages.

*Alternative considered:* coupling directly to `av` in the pipeline. Rejected — it would make testing require a live stream and block future sources. `FileReplaySource` behind the same interface lets the whole pipeline be developed and tested without network audio.

### D3. Two-tier segmentation: coarse chunker + whisper's built-in VAD
The chunker does **coarse** segmentation: it accumulates frames in a rolling buffer and emits a chunk on a silence/pause boundary or when a configured max duration (default ~30s) is reached. Within each chunk, faster-whisper's `vad_filter=True` does **fine** segmentation into sentence-level segments with timestamps. This keeps chunks bounded for the LLM while getting clean sentence boundaries for the cleaner.

*Alternative considered:* a separate standalone VAD (e.g., silero) in the chunker. Rejected for v1 — faster-whisper already provides VAD and timestamps, so a second VAD adds a dependency and a tuning surface for little gain. Fixed-duration windows were also rejected because they cut sentences mid-word.

### D4. Small overlap at chunk boundaries
Each chunk after the first prepends a short overlap (~0.5-1s) of the previous chunk's tail. This gives STT context so the first word of a chunk is not misheard, and gives the cleaner a little carry-over. Overlap-induced duplicate transcription is deduplicated downstream using segment timestamps.

*Alternative considered:* no overlap, relying purely on the cleaner's context window. Rejected — STT quality at hard boundaries suffers without any acoustic context.

### D5. Bounded context window for the cleaner (not rolling summary)
Each cleaning call receives the current raw chunk plus a small window (~2-3 sentences) of the immediately preceding cleaned text, for boundary continuity only. Cleaning is a local operation, so it scales to hours of audio without a rolling summary or hierarchical reduction.

*Alternative considered:* maintaining a rolling summary and feeding it to each cleaning call. Rejected — it adds an LLM call per chunk (defeating the purpose) and is unnecessary because cleaning does not need global context. (The *summarizer*, which is out of scope here, will need map-reduce/rolling summaries; that is a separate design.)

### D6. Degrade backpressure policy
Stages are connected by bounded queues. Capture must never block. If the STT queue fills, the policy is to keep the **raw transcript real-time** (STT has ~7x headroom, so this should rarely trigger) and let **cleaning lag** — pending raw chunks are cleaned after the stream ends. Raw transcript segments are never dropped. This converts a throughput problem into a bounded latency problem on the cleaning side instead of an unbounded-buffer OOM.

*Alternatives considered:* (a) drop oldest un-processed chunks to stay strictly live — rejected, it loses audio content; (b) unbounded queues — rejected, it converts overload into unbounded memory/latency growth. Degrade was chosen because it matches the product contract that the final cleaned output may be finished afterwards.

### D7. Append-only logs as the source of truth
Transcription appends segments (with time offsets) to an append-only raw transcript log; cleaning appends to an append-only cleaned transcript log. These logs are the durable source of truth; everything else is derived and rebuildable. This gives resumability after interruption and the ability to reprocess with a better model later.

*Alternative considered:* keeping state only in memory or in a single final file. Rejected — no resumability, no auditability, and a crash loses everything.

### D8. Per-stage lag watermarks
Each stage tracks a watermark (the stream time it has processed up to). Lag = current stream time − stage watermark. These are exposed so operators can see which stage is the limiter and whether the pipeline keeps pace. This makes the "minimum hardware" question empirical rather than guesswork.

### D9. Hardware assumptions (explicit)
Baseline: 6-8 CPU cores, 16 GB RAM, local ~4B Q4 LLM server, faster-whisper `small` int8 (~7x real time). On this box both STT and cleaning keep live pace; the limiter becomes jitter/bursts, not throughput. Below this (fewer cores, or a larger/slower model) the degrade policy engages and cleaning lags. These are assumptions to validate with the lag metrics, not guarantees.

## Risks / Trade-offs

- [Jitter and bursts on a live stream] → The rolling buffer and bounded queues absorb short bursts; lag metrics reveal sustained overload so it can be diagnosed rather than silently dropped.
- [LLM latency variance makes cleaning lag unpredictable] → Cleaning is explicitly best-effort; the raw log is always complete, and finalization flushes pending cleaning at end of stream.
- [Overlap causes duplicated transcription at seams] → Deduplicate by segment timestamps when assembling the final cleaned transcript; the small redundancy is worth the boundary quality.
- [Whisper's built-in VAD may merge or split segments differently than the chunker expects] → The chunker's max-duration cap bounds worst-case chunk size regardless of VAD behavior; fine segmentation is best-effort.
- [Single-process, single-thread GIL contention with CPU-bound whisper] → Whisper runs in its own worker thread; for a single stream this is acceptable. If CPU contention appears, move STT to a separate process (out of scope for v1).
- [`av`/FFmpeg network stream reliability varies by protocol] → Source errors are surfaced explicitly (per the audio-ingestion spec); the file-replay path remains available for testing when a stream is flaky.

## Migration Plan

This is a new capability layered onto an existing batch pipeline, so migration is additive:
1. Introduce the new modules (source, chunker, incremental workers, orchestrator) alongside the existing batch path.
2. Keep the existing one-shot batch entry point working for file-based runs; add a new entry point (or CLI subcommand) for live/streaming runs.
3. Extend `config/pipeline.yaml` with source, chunking, and pipeline settings; existing keys remain valid.
4. Once the streaming path is proven, the batch path can optionally be reimplemented on top of the same stages (single-chunk "stream"), but this is not required for this change.

Rollback: the new code is additive and behind a new entry point; disabling it restores the previous batch behavior with no data-format changes to existing runs.

## Open Questions

- Exact default values for chunk max duration, pause threshold, and overlap length — to be tuned empirically against real recordings; they are configuration, not architecture.
- Whether the STT worker should eventually run in a separate process to avoid GIL contention — deferred until lag metrics show it matters.
- The precise on-disk layout of the append-only logs within `data/runs/` — to be finalized during implementation, consistent with the existing run-directory convention.