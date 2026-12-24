# Proposal

## Why

Batch input is limited to local audio files. Recordings often live as videos
on platforms such as YouTube, forcing users to download and convert audio by
hand before a run. Accepting a video URL directly — with audio extraction as
an explicit first pipeline step — removes that manual step and fits the
project's no-system-ffmpeg stance.

## What Changes

- The CLI positional `audio` argument accepts an `http(s)` URL in addition to
  a local file path; local paths keep today's behavior unchanged.
- New resolution step for URL inputs: yt-dlp fetches the platform's best
  audio stream (native opus/m4a, no ffmpeg postprocessing), then PyAV decodes
  and re-encodes it to a 16 kHz mono MP3 via the bundled `libmp3lame` encoder.
- The resolved MP3 is written into the run directory as the first artifact
  (`00_audio.mp3`) and is the input consumed by the rest of the pipeline
  (STT, diarization, turns, cleaning, summarization) — all unchanged.
- `yt-dlp` is added as a core dependency (pure Python, no heavy transitive
  deps — unlike the optional diarization extra).
- New `--download-only` flag (with optional `--output PATH`): resolve the URL
  to a local MP3 and stop — no run directory, no transcription. Default
  destination is `data/downloads/<sanitized-title>.mp3` (configurable via
  `output.downloads_dir`). URL inputs only; combining the flag with a local
  file is rejected with a clear error.
- Scope: batch mode only. The streaming path is out of scope (it already
  accepts any FFmpeg-decodable URL). No cross-run download caching.

## Capabilities

### New Capabilities
- `remote-media-ingestion`: accepting a remote video URL as batch input and
  resolving it to a local MP3 audio file before the pipeline runs.

### Modified Capabilities
- `batch-pipeline`: the run artifact list gains a conditional artifact —
  when the input is a remote media URL, the resolved source audio MP3 is
  written first and is part of the run's artifacts.

## Impact

- `src/voice_knowledge_lab/cli.py`: URL detection on the positional argument,
  plus `--download-only` / `--output` flags.
- New module (e.g. `src/voice_knowledge_lab/media_resolver.py`): URL
  resolution, yt-dlp invocation, PyAV decode/encode to MP3.
- `src/voice_knowledge_lab/pipeline.py`: resolve URL input to a local MP3 in
  the run directory before STT; local-file path unchanged.
- `pyproject.toml`: `yt-dlp` core dependency.
- Tests: unit tests for URL detection and resolver (yt-dlp faked), per the
  project's stdlib-unittest convention.
- `README.md`: document URL input, the extraction step, and download-only mode.