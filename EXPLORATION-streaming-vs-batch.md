# Exploration notes: streaming vs batch, and diarization for streaming

Date: 2026-12-15 (explore-mode session, no code changed)

This file records the findings of an OpenSpec explore session about the
`--stream` switch, the differences between file and network capture, and the
feasibility of adding speaker diarization to the streaming path. It is a
thinking record, not a specification.

---

## 1. What `--stream` does

`--stream` is a CLI flag in `src/voice_knowledge_lab/cli.py` that switches
from the **batch** pipeline to the **streaming** pipeline:

```bash
uv run voice-knowledge-lab --stream --config config/pipeline.yaml
```

- The positional `audio` argument becomes optional (`nargs="?"`). Without
  `--stream` (or `--correct-run`), the CLI errors asking for an audio file.
- When set, it calls `run_streaming_pipeline(config_path, language)` and
  returns.
- `--roster` is **not** forwarded to the streaming path — diarization/roster
  is batch-only.
- `--correct-run` is checked before `--stream` (mutually exclusive branches).
- On completion the CLI prints the run directory and a final lag report
  (stream time + per-stage lag for `chunker`, `stt`, `cleaner`).

## 2. The streaming pipeline (`src/voice_knowledge_lab/streaming_pipeline.py`)

A threaded producer/consumer pipeline:

```
  audio source          chunker              STT               cleaner
      |                    |                  |                   |
  [capture thread] --> [chunker thread] --> [STT thread] --> [cleaner thread]
      frame_queue(64)     chunk_queue(16)    clean_queue(16)+spill
```

Plus an optional **metrics thread** writing `lag_metrics.jsonl` every
`pipeline.metrics_interval_seconds` (default 10 s).

### Stages

| Stage | What it does | Implementation |
|---|---|---|
| Capture | Reads PCM frames from the configured `AudioSource` (`read_frames(n)`, ~0.1 s frames at 16 kHz) | `audio_source.py`: `file_replay` (paced real-time) or `network_stream` (RTSP/RTP/HTTP via `av`) |
| Chunker | Splits frames into chunks at silence pauses or max duration | `chunker.py`: `AudioChunker`, config under `chunking:` (max 30 s, pause threshold 0.8 s, 0.5 s overlap, silence RMS 0.005, min 3 s) |
| STT | Transcribes each chunk with faster-whisper | `incremental_stt.py`: `IncrementalTranscriber`, appends to `raw_transcript.jsonl` per segment |
| Cleaner | LLM cleanup with a bounded window of prior cleaned sentences | `incremental_cleaning.py`: `IncrementalCleaner` via `LlamaServerClient`, appends to `cleaned_transcript.jsonl` |

### Key design properties

- **Bounded queues** (`pipeline.queue_size`, default 16) decouple stages so
  slow downstream work never stalls capture.
- **Degrade backpressure policy**: the raw transcript stays real-time and raw
  segments are never dropped. If the clean queue fills up, chunks spill to an
  in-memory FIFO (`_clean_spill`) and are cleaned later, order preserved
  (queue-first, spill-second). The spill high-water mark is tracked and
  reported.
- **Lag watermarks**: each stage tracks the stream time it has processed;
  `lag_report()` exposes `lag = stream_time - watermark` per stage.
- **Graceful shutdown**: end-of-stream, `stop()`, or Ctrl-C stop capture and
  drain everything queued/in flight — no processed data is lost. Logs flush
  after every append.
- **Error surfacing**: source/STT/cleaner errors are captured per stage and
  reported in `stream_summary.json` under `errors` (never silent). Source
  errors are re-raised at the end.
- **No diarization, no summarization** in streaming mode — those are
  batch-path features. Streaming produces raw + cleaned transcripts only.

### Config sections used

Only three sections feed the streaming path (in `config/pipeline.yaml`):

- `source:` — type (`file_replay` / `network_stream`), `path`/`url`,
  `sample_rate`, `frame_duration_seconds`, `realtime` pacing
- `chunking:` — audio chunking parameters (see stage table above)
- `pipeline:` — `queue_size`, `metrics_interval_seconds`,
  `cleaner.context_window_sentences`

Plus shared `stt:` (model path, device, compute_type) and `llm:` (cleaner
step's base_url/model/temperature). The `turns:`, `diarization:`, and
`llm.chunking` (transcript chunking) sections are batch-only.

### Run directory and outputs

Run dir: `data/runs/<timestamp>_stream/`:

| File | Content |
|---|---|
| `raw_transcript.jsonl` / `.txt` | append-only raw STT segments / human-readable |
| `cleaned_transcript.jsonl` / `.txt` | append-only LLM-cleaned segments / human-readable |
| `lag_metrics.jsonl` | periodic lag samples during the run |
| `stream_summary.json` | source, wall clock, final lag report, error per stage, segment counts |

### Tests

Covered by `tests/test_streaming_pipeline.py` (plus `test_audio_source.py`,
`test_chunker.py`, `test_incremental_stt.py`, `test_incremental_cleaning.py`).
The orchestrator takes injected fake source/transcriber/cleaner, so tests run
without real models. Spec: `openspec/specs/streaming-pipeline/` (5
requirements); archived change
`openspec/changes/archive/2026-12-11-add-live-stream-ingestion-pipeline`.

### Minor observations

- In `StreamingPipeline.run()`, if `source.open()` or an early stage raises,
  threads are daemon and simply die; partial artifacts survive because logs
  flush per append (matches design intent).
- The metrics thread join has a 1 s timeout, so a sample in flight may or may
  not land; the final sample is always written explicitly in
  `_write_final_artifacts`.

---

## 3. File replay vs. network stream capture

Both share the same decoding machinery: `FileReplaySource` and
`NetworkStreamSource` both extend `_AvPcmSource` (av/FFmpeg decode ->
float32 mono PCM at 16 kHz, same buffering, same frame reads). The
differences are narrow but real:

| Aspect | `file_replay` | `network_stream` |
|---|---|---|
| Pacing | `realtime: true` sleeps to emit at wall-clock pace (`time.monotonic()` pacing in `read_frames`) — simulates a live source | No pacing: reads as fast as packets arrive |
| End of data | Clean EOF -> empty array -> pipeline finalizes gracefully | EOF is ambiguous: real end, or a transient drop? |
| Failure modes | "file not found" at open; decode errors | Disconnects, network hiccups -> `AudioSourceError` ("stream failure on ...") |
| Behavior on error | Rare | Currently: the capture thread records `_source_error`, puts the `None` sentinel, and the pipeline **finishes normally** with the error recorded in `stream_summary.json` |

**Key gap:** a network drop currently looks like end-of-stream to the
orchestrator — there is no reconnect logic and no distinction between "stream
ended" and "stream broke." Fine for a test/dev tool; the first thing to
harden for real live deployment.

Functionally, the pipeline downstream is identical. The only semantic
differences are pacing and how termination/failure is signaled.

---

## 4. Pipeline map: files/classes shared vs. pipeline-specific

```
                         +---------------------------------------------------------------+
                         |                    cli.py :: main()                           |
                         |   audio file?  --stream?  --correct-run?                      |
                         +------------+------------------+---------------+---------------+
                                      |                  |               |
              batch (no flags)        |   --stream       |  --correct-run| --merge
                                      v                  v               v
                 +--------------------------------+  +--------------------+  +--------------------+
                 | pipeline.py                    |  | streaming_pipeline |  | speaker_overrides  |
                 | run_first_three_steps()        |  | .py                |  | .py                |
                 +--------------------------------+  | run_streaming_     |  | apply_corrections()|
                                                     | pipeline()         |  | (no model calls)   |
                                                     +--------------------+  +--------------------+

  ================================ BATCH =================================  ==  ====== STREAM ======

  audio file
      |
      v
  +----------------------+
  | stt.py               |          +---------------------------+
  | SpeechToTextEngine   |          | audio_source.py           |
  | .transcribe()        |          | build_source()            |
  | (VAD slicing)        |          |  FileReplaySource         |
  +----------+-----------+          |  NetworkStreamSource      |
             |                      |  (_AvPcmSource shared)    |
             |                      +-------------+-------------+
             |                                    | frames (100 ms PCM)
             |                                    v
             |                      +---------------------------+
             |                      | chunker.py                |     NOT shared - different
             |                      | AudioChunker.feed/finalize|     chunking strategies:
             |                      | (silence/max-duration)    |     batch slices at VAD
             |                      +-------------+-------------+     (stt.slice_seconds),
             |                                    | AudioChunk        streaming chunks at
             |                                    v                   pauses (chunking:*)
             |                      +---------------------------+
             |                      | incremental_stt.py        |
             |                      | IncrementalTranscriber    |     SAME MODEL, DIFFERENT WRAPPER
             |                      | RawTranscriptLog (jsonl)  |     (faster-whisper): batch uses
             |                      +-------------+-------------+     SpeechToTextEngine.transcribe,
             |                                    | segments          streaming uses per-chunk
             |                                    v                   transcribe_chunk
             |                      +---------------------------+
             |                      | diarizer.py               |
             |                      | run_diarization()         |     BATCH ONLY
             |                      | (pyannote, whole file)    |     (degrades on failure)
             |                      +-------------+-------------+
             |                                    | SpeakerSpan[]
             |                                    v
             |                      +---------------------------+
             |                      | turns.py                  |
             |                      | split_segments/iter_turns |     BATCH ONLY
             |                      +-------------+-------------+
             |                                    | Turn[]  -> 01_raw_turns.jsonl
             |                                    v
             |                      +---------------------------+
             |                      | cleaner.py                |
             |                      | TranscriptCleaner         |     DIFFERENT IMPLEMENTATIONS,
             |                      | (turn groups, repair)     |     same LLM server
             |                      +-------------+-------------+
             |                                    |  -> 02_cleaned_turns.json
             |                                    v
             |                      +---------------------------+
             |                      | summarizer.py             |
             |                      | TextSummarizer            |     BATCH ONLY
             |                      +---------------------------+     (map-reduce)
             |                                    |  -> 03_summary.md
             +----------------+-------------------+-----------------------+
                              |                   |                       |
                              v                   v                       v
                   +----------------+  +---------------------+  +---------------------+
                   | llm_client.py  |  | transcript_chunker  |  | speakers.py         |
                   | LlamaServer-   |  | .py (token budget,  |  | load_roster,        |
                   | Client (HTTP)  |  |  sentence split)    |  | resolve_label_to_name|
                   +----------------+  +---------------------+  +---------------------+
                     COMMON: both cleaning paths call the local LLM server

                     COMMON data models: models.py (AudioChunk, TranscriptSegment,
                     CleanedSegment), schemas.py (Turn, SpeakerSpan,
                     SpeakerAttribution, ...), pipeline.py::load_config
```

Summary of ownership:

- **Truly common**: `cli.py`, `pipeline.py::load_config`,
  `llm_client.py::LlamaServerClient`, the faster-whisper STT model itself,
  `models.py`, `schemas.py`.
- **Shared concept, re-wrapped implementation**: STT (`stt.py` batch vs
  `incremental_stt.py` streaming), cleaning (`cleaner.py` batch vs
  `incremental_cleaning.py` streaming).
- **Streaming-only**: `audio_source.py`, `chunker.py`,
  `streaming_pipeline.py`.
- **Batch-only**: `diarizer.py`, `turns.py`, `summarizer.py`, `speakers.py`,
  `speaker_overrides.py`.
- **Empty placeholders** (planned, not implemented): `concept_map.py`,
  `hypertext.py` (schemas for `ConceptMap`/`HypertextDocument` exist in
  `schemas.py`; TODO.md lists "creare una mappa concettuale" as the one open
  item).

---

## 5. Diarization for the streaming path — feasibility

**Plumbing is easy; the algorithm is the hard part.**

The tension:

```
 BATCH diarization (current)          STREAMING need
 ---------------------------------    ---------------------------------
 decode WHOLE file into memory        audio arrives continuously
 one pyannote pass over everything    labels must appear ~now-ish
 global clustering over all           clustering must work on partial
   embeddings -> consistent labels      windows, and labels must stay
                                        consistent ACROSS windows
```

pyannote community-1 is fundamentally **offline/global**: it segments the
whole recording, embeds every segment, and clusters all embeddings together
so `SPEAKER_0` means one person for the entire file. Calling
`run_diarization()` per chunk does not work — chunk N's `SPEAKER_0` and
chunk N+1's `SPEAKER_0` are unrelated.

### Options (cheapest to most ambitious)

**A. Post-hoc labeling (best fit for this project's philosophy)**

```
 capture --> chunker --> STT --> raw transcript     (real-time, unchanged)
                    \--> diarizer thread            (catches up, like cleaner)
                            runs pyannote on a rolling buffer
                            attaches speaker labels to segments AFTER the fact
```

The streaming path already has the "raw stays real-time, cleaning catches up
afterwards" pattern — diarization would be a third catch-up stage. Effort:
moderate. Hard parts: rolling buffer management (current `run_diarization`
holds the entire waveform in memory — unbounded for a long live stream), and
**label continuity** across overlapping windows (needs an embedding-based
matcher: keep voiceprints per label, match new windows against them).

**B. Online diarization pipeline**

pyannote has been moving toward online/streaming diarization variants. If a
suitable model exists, this replaces the whole continuity problem — but it
is a dependency/model research spike; verify what is actually available
before betting on it.

**C. Per-chunk diarization + re-clustering**

Diarize each chunk, then re-cluster all embeddings at the end to fix
identities. Simplest code, worst intermediate quality (labels churn until
finalization), still needs the whole embedding history. Ranked lowest.

### Constraints that apply to any option

- **Latency budget**: on the 16-core CPU box, pyannote runs at ~0.7–2x real
  time (README spike notes). In a separate thread capture never stalls and
  queues absorb it, but the diarization lag watermark would drift on live
  audio unless the model keeps up.
- **Degradation contract exists already**: the batch path's "diarization
  fails -> degrade to constant label, record status" pattern
  (`DiarizationUnavailableError`) maps cleanly onto streaming. Same policy,
  new stage.
- **Scope decision needed first**: streaming currently produces no turns at
  all (`turns.py` is batch-only). "Diarization for streaming" implicitly also
  means deciding whether streaming should produce *turns*
  (speaker-attributed segments) or just label the existing raw/cleaned
  segments. That changes the output artifact shape.

### Recommendation from the exploration

Option A: it reuses two patterns the codebase already has (catch-up stages +
degrade-not-fail); the genuinely new work is the rolling buffer and a
label-continuity matcher.

### Open questions

1. Is the goal speaker-aware streaming for real live use, or experimentation?
2. Labels on the raw transcript retroactively, or a separate
   speaker-attributed output? (Decides whether `turns` enter the picture.)
3. If live: is network-drop reconnect handling in scope for the same change?

---

## Where work would continue

- To formalize any of this as an OpenSpec change:
  `openspec new change "<name>"` then proposal/design/tasks.
- Relevant existing specs: `streaming-pipeline` (5 reqs),
  `speaker-turns` (7 reqs), `audio-chunking`, `audio-ingestion`.