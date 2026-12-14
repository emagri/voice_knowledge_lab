# Voice Knowledge Lab

Pipeline for transcribing, cleaning, and summarizing audio with local models.

Two modes:

- **Batch**: run the full STT → Clean → Summarize pipeline on a recorded file.
- **Streaming**: ingest a live audio stream (or real-time file replay), producing a raw transcript in near-real time while transcription-free cleaning catches up afterwards.

## Prerequisites

- [uv](https://docs.astral.sh/uv/) and the local virtualenv (`.venv`).
- A local LLM server (llama.cpp / Ollama) serving a chat model, per `config/pipeline.yaml`
  (default `http://localhost:9091/v1`). Required for the cleaning and summarization stages.
- The faster-whisper model referenced by `stt.model_size` in the config
  (local path `/mnt/LLMs/models/faster-whisper-small`, CPU/int8).
- No system `ffmpeg` needed — audio decoding goes through the `av` Python package.

## Run

```bash
# Batch mode: STT → Clean → Summarize on a file
uv run voice-knowledge-lab data/samples/Patrimoniale.mp3 --config config/pipeline.yaml

# Streaming mode: live ingestion with real-time file replay as the source
uv run voice-knowledge-lab --stream --config config/pipeline.yaml
```

Options:

| Option | Description |
|---|---|
| `audio` | Input audio file (`.wav`, `.mp3`, `.m4a`); required unless `--stream` |
| `--config` | Path to YAML config (default `config/pipeline.yaml`) |
| `--language` | Optional language code (e.g. `en`, `it`) |
| `--stream` | Run the streaming pipeline (uses the `source`, `chunking`, `pipeline` config sections) |

The streaming source is configured in `config/pipeline.yaml` under `source.type`
(`file_replay` for testing, `network_stream` for live audio).

## Output

Each run writes to a timestamped directory under `data/runs/`:

- Batch: `01_raw_transcript.txt`, `02_cleaned_text.txt`, `03_summary.md`, `run_summary.json`.
  Artifacts are written **incrementally**: the run directory is created at start and each
  file appears as soon as its step completes, so a failure in a later step never destroys
  earlier work. When a step fails, the CLI prints the failing step (and chunk, when the
  input was chunked) plus the run directory holding any partial artifacts, and exits non-zero.
- Streaming: `raw_transcript.jsonl` (+ `.txt`), `cleaned_transcript.jsonl` (+ `.txt`),
  `lag_metrics.jsonl`, `stream_summary.json`.

## Batch pipeline: long recordings, bounded LLM calls

Long transcripts are split at sentence boundaries (`llm.chunking.max_chunk_tokens`,
default 2000 estimated tokens) and each chunk gets its own LLM call; consecutive chunks
carry a bounded window of prior cleaned sentences (`llm.chunking.context_window_sentences`,
default 3) as context only. The summarizer uses the same chunk budget, falling back to
map-reduce when the cleaned text exceeds it.

LLM calls are bounded and thinking is off by default:

| Config key | Default | Meaning |
|---|---|---|
| `llm.timeout_seconds` | `600.0` | Per-call HTTP timeout (overridable per step via `llm.steps.<step>.timeout_seconds`) |
| `llm.max_tokens_cap` | `4096` | Hard cap on requested generation per call (always an integer) |
| `llm.steps.<step>.enable_thinking` | `false` | Request model thinking/reasoning output off; if the server returns reasoning content anyway, it is excluded from the output and flagged as `reasoning_content_unexpected` in step metadata |
| `llm.chunking.max_chunk_tokens` | `2000` | Transcript chunk size for cleaning/summarizing |
| `llm.chunking.context_window_sentences` | `3` | Prior cleaned sentences carried between chunks |

Thinking stays disabled by default because reasoning tokens are generated before any
visible answer: at local generation speeds (~10 tokens/sec) they would multiply cleaning
latency several-fold with no benefit for punctuation/typo fixing.

## Tests

No pytest — tests are stdlib `unittest`. Run each module:

```bash
PYTHONPATH=src .venv/bin/python -m unittest tests.test_<name>
```

(STT and LLM are faked in unit tests; the real-model paths are covered by the e2e runs.)
