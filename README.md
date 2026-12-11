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

- Batch: transcript, cleaned transcript, and summary artifacts.
- Streaming: `raw_transcript.jsonl` (+ `.txt`), `cleaned_transcript.jsonl` (+ `.txt`),
  `lag_metrics.jsonl`, `stream_summary.json`.

## Tests

No pytest — tests are stdlib `unittest`. Run each module:

```bash
PYTHONPATH=src .venv/bin/python -m unittest tests.test_<name>
```

(STT and LLM are faked in unit tests; the real-model paths are covered by the e2e runs.)
