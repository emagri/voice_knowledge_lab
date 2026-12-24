# Tasks

## 1. Dependency

- [x] 1.1 Add `yt-dlp` as a core dependency in `pyproject.toml`; run `uv sync` and verify `import yt_dlp` succeeds in `.venv`.

## 2. Media resolver

- [x] 2.1 Create `src/voice_knowledge_lab/media_resolver.py` with URL detection (`http://`/`https://` scheme check) and a resolve function: yt-dlp Python API fetches the native bestaudio stream to a temp file, then PyAV decodes, resamples to 16 kHz mono, and encodes MP3 via `libmp3lame`; wrap failures (unsupported site, network error, no audio stream) in a clear error naming the URL; add unit tests with a faked yt-dlp in `tests/test_media_resolver.py` (stdlib unittest) and verify `PYTHONPATH=src .venv/bin/python -m unittest tests.test_media_resolver` passes.

## 3. Pipeline and CLI integration

- [x] 3.1 In `pipeline.py`, resolve URL inputs to `<run_dir>/00_audio.mp3` as the first artifact before STT, leaving local-file runs untouched; extend the run-summary metadata with the input kind (url vs file) and source URL; add unit tests with a faked resolver covering both paths and verify the test module passes.
- [x] 3.2 In `cli.py`, accept the URL as the positional `audio` argument (no new flag) and surface resolver failures with the URL and cause, exiting non-zero while preserving the run directory; add a CLI-level test with a faked resolver and verify it passes.
- [x] 3.3 Add `--download-only` (URL inputs only; local file combination rejected with a clear error) and optional `--output PATH`: resolve to a local MP3 with no run directory and no pipeline steps; default destination `output.downloads_dir` config key (default `data/downloads`) with a filesystem-sanitized title-derived filename and numeric suffix on collision; add CLI tests with a faked resolver and verify they pass.
- [x] 3.4 Update `README.md`: document URL input in the Run section and options table, note the `00_audio.mp3` artifact and the no-system-ffmpeg extraction, document `--download-only` / `--output`, and mention upgrading yt-dlp when a platform breaks; verify the documented commands match the implemented behavior.

## 4. Integration verification

- [x] 4.1 Run the full unittest suite (`PYTHONPATH=src .venv/bin/python -m unittest discover -s tests`), one real end-to-end run resolving a short public video URL through the CLI (confirm the run directory contains `00_audio.mp3` plus the normal artifacts), and one `--download-only` invocation (confirm the MP3 lands in `data/downloads/` and no run directory is created).

## Workflow follow-up

- Archive the change after the project's review requirements are satisfied.
- Verify the archived result.