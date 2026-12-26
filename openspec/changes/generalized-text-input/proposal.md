# Proposal

## Why

The pipeline only accepts audio (file or media URL), but much of the knowledge the lab should capture already exists as text: interview transcripts, subtitles, articles, notes. Forcing users to synthesize audio to process text is needless friction, and the program cannot tell the user *why* a run took the path it did. Generalizing ingestion to text — with automatic input detection and explicit triage tags — makes the lab a general knowledge pipeline, not just a voice one.

## What Changes

- **Triage stage for batch input** (files and URLs): classify the input as text or media before any heavy work. Local files are sniffed by extension/content; URLs are probed (media-site recognition first, then fetch) to decide text vs. media.
- **Text ingestion**: text inputs (local file or URL) enter the pipeline at the turn-formation boundary, skipping resolution/STT/diarization, then continue through clean and summarize like any audio run.
- **Text parsing tiers**: deterministic parsing for structured formats (`.srt`, `.vtt`) into real multi-speaker turns; HTML-to-text extraction for web pages; an LLM tier for unstructured prose that decides monologue vs. dialogue and assigns speakers (best-effort, fallback to a single constant label).
- **Triage tags**: the detected input type (e.g. `text/srt`, `text/html`, `text/prose`, `media/url`, `media/file`) is persisted in the run artifacts and printed at run start; the frontend displays them.
- **BREAKING (schema)**: turn timings become optional — text-derived turns have no timestamps. Downstream consumers (frontend, `--correct-run`) must tolerate turns without times.
- **Diarization enabled by default** in `config/pipeline.yaml`; runs degrade gracefully when the optional dependency or HF access is missing (already the case), but the README setup path becomes required for diarized output.
- **Frontend updates**: launch runs with text inputs, render turns without timestamps, and show triage tags per run.
- Audio and media URL inputs are **always assumed to contain speech** — no music/audio classification is added; users who want only the MP3 keep using `--download-only`. `--stream` is unchanged and text inputs do not apply to streaming mode.

## Capabilities

### New Capabilities

- `input-triage`: automatic classification of batch input (local file or URL) into text vs. media, with the detected type persisted as triage tags in run artifacts and reported at run start.
- `text-ingestion`: accepting text input from files and URLs, parsing it into speaker turns (deterministic structured formats, extracted web pages, LLM-inferred prose dialogue), and feeding those turns into the existing clean/summarize stages.

### Modified Capabilities

- `remote-media-ingestion`: URL inputs are triaged before resolution — media URLs keep the existing resolve-to-MP3 path, while non-media URLs are handled as text input instead of failing resolution.
- `speaker-turns`: turn timings become optional so text-derived turns (no audio clock) are valid batch artifacts.
- `frontend-app`: launching text inputs, displaying timestamp-less turns, and surfacing triage tags.

## Impact

- **Code**: `cli.py` (input handling, triage tags output), `pipeline.py` (entry at turn formation for text runs), new triage/text-parsing modules, `media_resolver.py` (URL probe), `schemas.py` (optional turn timings), `turns.py` (text turn construction), `frontend/server.py` + static UI (launch, rendering, tags).
- **Config/docs**: `config/pipeline.yaml` (diarization default), `README.md` (text input usage, diarization setup now required for diarized runs).
- **Dependencies**: new text-parsing/extraction dependencies (e.g. HTML readability extraction); the LLM prose tier reuses the existing local LLM server — no new service.
- **Existing behavior preserved**: audio batch runs, `--download-only`, `--stream`, and `--correct-run` keep their semantics; audio runs are unaffected by nullable timings.
