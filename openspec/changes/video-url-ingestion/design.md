# Design

## Context

See proposal.md — Why. Current state that shapes the approach:

- The batch pipeline consumes a local file path: `stt.py` and `diarizer.py`
  both decode via `faster_whisper.audio.decode_audio` (PyAV under the hood);
  nothing else in the pipeline cares where the file came from.
- The project avoids a system ffmpeg: decoding goes through the `av` Python
  package, whose bundled ffmpeg includes `libmp3lame` (verified in `.venv`).
- Heavy or fragile dependencies are packaged as optional extras (diarization
  extra), with a documented re-sync footgun.
- Run artifacts are numbered incrementally (`01_raw_turns.jsonl`,
  `02_cleaned_turns.json`, `03_summary.md`), written as each step completes.

## Goals / Non-Goals

**Goals:**
- One new pipeline step: resolve a URL input to a local MP3 before STT.
- Zero changes to downstream stages; the resolved MP3 is just "the input file".
- Works with no system ffmpeg and no extra uv flags after `uv sync`.

**Non-Goals:**
- Streaming-mode URL sources (already covered by `NetworkStreamSource` for
  decodable URLs; a yt-dlp-backed live source is a separate future change).
- Cross-run download caching.
- Local-file inputs: no conversion, no new artifacts for them, and no
  `--download-only` (rejected combination).
- Video downloads beyond audio: only the audio stream is ever fetched.

## Decisions

1. **yt-dlp as a core dependency, used via its Python API.**
   Pure Python, small, no heavy transitives — unlike torch, it doesn't justify
   an optional extra, and the extra's re-sync footgun would hurt a
   user-facing feature. The Python API (`yt_dlp.YoutubeDL`) avoids shelling
   out to a binary and keeps failure modes in-process and testable with a
   fake. Alternative considered: subprocess CLI — rejected for testability.

2. **Fetch native `bestaudio`, then PyAV re-encode to 16 kHz mono MP3.**
   yt-dlp downloads the platform's native audio stream (opus/m4a for YouTube)
   with no postprocessing, so no system ffmpeg is needed. A PyAV pass decodes
   it, resamples to 16 kHz mono, and encodes MP3 via bundled `libmp3lame`.
   16 kHz mono matches what STT and diarization use anyway, so no quality is
   lost downstream. Alternatives considered:
   - `yt-dlp -x --audio-format mp3` — requires system ffmpeg; rejected.
   - Keep native opus/m4a as pipeline input — works with `decode_audio`, but
     the user explicitly asked for an MP3 extraction step, and MP3 is the
     portable format for re-runs and inspection.

3. **The resolved MP3 is `<run_dir>/00_audio.mp3`, written first.**
   It follows the existing numbered-artifact convention, is the first file of
   a URL run, and doubles as the pipeline input — no temp file, no copy.
   Local-file runs write no `00_audio.mp3` (behavior unchanged).

4. **URL detection: positional argument with an `http://`/`https://` scheme.**
   Simple, unambiguous, no new flag. A bare filename can never start with
   `http://`, so there is no misclassification risk.

5. **New module `media_resolver.py`** (not the empty `audio_io.py` stub):
   URL detection, yt-dlp download to a temp location, PyAV decode/encode,
   move into the run dir. One cohesive responsibility, mirrors the flat
   module layout of the package.

6. **Failure handling follows the existing pattern.** Resolution failure is
   reported with the URL and cause, exits non-zero and — in pipeline mode —
   leaves the run directory (with any earlier artifacts) on disk, consistent
   with `PipelineStepError` reporting.

7. **Download-only mode: `--download-only` + optional `--output PATH`.**
   Resolves the URL to an MP3 and exits — no run directory, no pipeline.
   Default destination: `output.downloads_dir` config key (default
   `data/downloads`), filename derived from the media title reported by
   yt-dlp, sanitized for the filesystem; `--output` overrides the path.
   URL inputs only: with a local file the MP3 already exists, so the
   combination is rejected with a clear error rather than silently
   re-encoding. Alternative considered: creating a run directory holding
   only the MP3 — rejected, a run directory implies pipeline artifacts and
   would pollute `data/runs` with non-runs.

## Risks / Trade-offs

- [YouTube/platform changes break yt-dlp] → yt-dlp is maintained actively;
  document `uv lock --upgrade-package yt-dlp` as the fix in the README.
- [Long videos mean long download times before transcription starts] →
  resolution is a visible first step with progress reported; acceptable for
  on-demand batch use. Caching (future task) would help repeats.
- [Platform ToS may restrict downloading] → user's responsibility; the tool
  does not bypass authentication or paywalls and only fetches public media.
- [PyAV encode of a long stream could grow memory if not incremental] →
  decode/encode packet-by-packet with a bounded buffer, same pattern as
  `audio_source.py`.
- [16 kHz mono MP3 discards stereo/hi-fi] → deliberate: matches the pipeline's
  internal format; the MP3 is a working artifact, not an archive copy.
- [Title-derived filenames can collide or contain odd characters] → sanitize
  the title; on collision in the downloads directory, append a numeric
  suffix. `--output` is the escape hatch.

## Migration Plan

None — additive feature; existing local-file invocations are unaffected.