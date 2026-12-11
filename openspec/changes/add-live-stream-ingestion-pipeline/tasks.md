# Tasks

## 1. Scaffolding and configuration

- [ ] 1.1 Add configuration keys for source type, chunking (max duration, pause threshold, overlap), and pipeline settings to `config/pipeline.yaml`; verify the file parses and existing keys remain valid
- [ ] 1.2 Create the new module files under `src/voice_knowledge_lab/` (audio source, chunker, incremental workers, orchestrator) as empty/stub modules; verify the package imports cleanly
- [ ] 1.3 Add a data model for chunks and transcript segments (time offsets, text) consistent with `schemas.py`; verify a unit test constructs and round-trips a chunk and a segment

## 2. Audio source layer (audio-ingestion)

- [ ] 2.1 Define the `AudioSource` interface (open, read frames, close) and verify a stub implementation satisfies it in a unit test
- [ ] 2.2 Implement `FileReplaySource` that reads a recorded file and emits PCM frames at real-time pace; verify with a unit test that frames are emitted continuously and stop at end of file
- [ ] 2.3 Implement `NetworkStreamSource` using `av`/FFmpeg to open a network stream and decode to PCM at the configured sample rate; verify by decoding a short local stream/container and asserting PCM frames are produced
- [ ] 2.4 Implement source failure reporting (disconnection/decode errors surfaced, not silent); verify a unit test triggers a failure and observes the error
- [ ] 2.5 Document the source interface and how to add a new source in the module docstring or `README.md`; verify the documented example matches the implemented interface

## 3. Audio chunker (audio-chunking)

- [ ] 3.1 Implement the rolling-buffer chunker that emits a chunk on a silence/pause boundary; verify with a unit test feeding synthetic audio containing a pause
- [ ] 3.2 Implement the maximum-duration cap that emits a chunk when reached without a pause; verify with a unit test feeding continuous audio longer than the cap
- [ ] 3.3 Implement boundary overlap (prepend previous chunk's tail to the next); verify with a unit test that consecutive chunks share the configured overlap
- [ ] 3.4 Ensure continuous coverage with no dropped frames and attach start/end time metadata to each chunk; verify with a property-style unit test that chunk time ranges cover the input without gaps
- [ ] 3.5 Document chunker configuration and behavior; verify the documented defaults match the code

## 4. Incremental transcription (incremental-transcription)

- [ ] 4.1 Implement an incremental STT worker that transcribes each chunk as it arrives (reusing faster-whisper with `vad_filter=True`); verify with a unit test using a short audio chunk
- [ ] 4.2 Implement the append-only raw transcript log writer that appends segments with time offsets in stream order; verify with a unit test that segments append without overwriting and preserve order
- [ ] 4.3 Implement resume-from-last-position using the raw log; verify with a unit test that a restarted worker continues from the last written offset
- [ ] 4.4 Document the raw log format and location; verify the documented format matches what the writer produces

## 5. Incremental cleaning (incremental-cleaning)

- [ ] 5.1 Implement an incremental cleaning worker that cleans each raw chunk via the LLM with a bounded context window (current chunk + small prior-cleaned window); verify with a unit test that the prompt contains only the bounded window
- [ ] 5.2 Implement the append-only cleaned transcript log writer; verify with a unit test that cleaned text appends in order without overwriting
- [ ] 5.3 Implement end-of-stream finalization that flushes pending cleaning into a complete cleaned transcript; verify with a unit test that pending chunks are cleaned after the stream ends
- [ ] 5.4 Document the cleaning context-window behavior and the lag contract; verify the documentation matches the implementation

## 6. Pipeline orchestration (streaming-pipeline)

- [ ] 6.1 Wire the stages into worker threads connected by bounded queues (capture → chunker → STT → cleaner); verify with an integration test that frames flow through all stages
- [ ] 6.2 Implement the degrade backpressure policy (raw transcript stays real-time, cleaning may lag, no raw loss); verify with a test that simulates a slow cleaner and asserts raw segments are retained
- [ ] 6.3 Implement per-stage lag watermarks and expose lag metrics; verify with a test that lag is computed and reported during a run
- [ ] 6.4 Implement graceful shutdown on end-of-stream or interruption, preserving processed data; verify with a test that interrupts a run and checks no processed data is lost
- [ ] 6.5 Add a CLI entry point (subcommand or flag) to run the streaming pipeline; verify by running it against a file-replay source end to end

## 7. Integration and verification

- [ ] 7.1 Run an end-to-end streaming run using `FileReplaySource` against a sample recording; verify a complete raw and cleaned transcript are produced under `data/runs/`
- [ ] 7.2 Confirm the existing one-shot batch entry point still works unchanged; verify by running the batch path on a sample file
- [ ] 7.3 Collect lag metrics from the end-to-end run and record observed throughput vs. real time; verify the metrics are reported and consistent with the design's hardware assumptions

## Workflow follow-up

- Archive the change after the project's review requirements are satisfied.
- Verify the archived result.