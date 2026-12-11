# Proposal

## Why

The current pipeline is batch-only: it transcribes, cleans, and summarizes a complete audio file in a single pass. The cleaner and summarizer each send the *entire* transcript to the LLM in one call, which does not scale beyond a few minutes of audio and provides no real-time behavior. To support live audio — and long recordings processed continuously — the pipeline must ingest audio as a stream, segment it, and run transcription and cleaning incrementally, chunk by chunk, keeping the real-time path fast and deferring heavy steps.

## What Changes

- Add a pluggable **audio source** layer with a network-stream adapter (FFmpeg/`av`) as the primary target and a file-replay adapter for testing. Microphone capture is deferred to a later change.
- Add an **audio chunker** that segments a continuous stream into STT-ready chunks using silence/VAD boundaries with a max-duration cap and a small overlap for boundary continuity.
- Convert **transcription** from whole-file to incremental chunk-by-chunk processing, appending segments to an append-only raw transcript log.
- Convert **cleaning** from a single whole-transcript LLM call to incremental per-chunk cleaning with a small bounded context window, appending to an append-only cleaned transcript log.
- Add **queue-based stage orchestration** (worker threads + bounded queues) with a "degrade" backpressure policy: the raw transcript stays real-time and is never dropped; cleaning is best-effort and may lag, completing after the stream ends.
- Add **lag watermarks/metrics** per stage to observe whether the pipeline keeps pace with the live stream.
- Defer **summarization, concept-graph, and hypertext** generation to post-processing on the finalized cleaned transcript (out of scope for this change).

## Capabilities

### New Capabilities
- `audio-ingestion`: pluggable live audio sources and stream capture (network stream primary, file replay for testing).
- `audio-chunking`: segmentation of a continuous audio stream into STT-ready chunks.
- `incremental-transcription`: chunk-by-chunk speech-to-text producing an append-only raw transcript log.
- `incremental-cleaning`: chunk-by-chunk LLM cleaning producing an append-only cleaned transcript log.
- `streaming-pipeline`: stage orchestration via queues, backpressure/degrade policy, lag metrics, and end-of-stream finalization.

### Modified Capabilities
<!-- None: the project has no existing specs. -->

## Impact

- New modules under `src/voice_knowledge_lab/`: audio source abstraction, chunker, incremental STT/cleaning workers, pipeline orchestrator.
- Existing `stt.py`, `cleaner.py`, `pipeline.py`, and `cli.py` are refactored/extended to support incremental chunk processing; the existing one-shot batch path is retained where compatible.
- No new runtime dependency for the network stream (`av`/FFmpeg is already a dependency); microphone capture would add `sounddevice` (deferred).
- New runtime artifacts under `data/runs/`: append-only raw and cleaned transcript logs.
- `config/pipeline.yaml` extended with source, chunking, and pipeline settings.