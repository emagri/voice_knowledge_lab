# Design

## Context

See proposal.md — Why. Current state that shapes the approach:

- Batch entry is `cli.py` → `pipeline.run_first_three_steps(audio_path, ...)`: step 0 resolves URLs to MP3, then STT → diarization → turns → clean → summarize. Every step assumes an audio file on disk.
- `media_resolver.is_url()` already distinguishes file vs URL; `resolve_media_to_mp3` uses yt-dlp + PyAV, no system ffmpeg.
- `schemas.Turn` requires `start_seconds`/`end_seconds` (deliberate invariant, documented in the model).
- Diarization already degrades gracefully (`DiarizationUnavailableError` → status `unavailable`, run continues); `config/pipeline.yaml` defaults `diarization.enabled: false`.
- The local LLM server is a hard dependency for clean/summarize (`llm_client.py`), so an LLM call at triage adds no new service.
- Frontend (`frontend/server.py`) couples to the CLI only via argv + run artifacts (spec `frontend-app`).

## Goals / Non-Goals

**Goals:**

- One entry point for batch input (file or URL) that routes to the audio pipeline or the text pipeline with no user-side mode selection beyond the input itself.
- Uniform run artifacts for both input types, so the frontend, `--correct-run`, and future consumers need one code path.
- Triage tags as a first-class, persisted run fact.

**Non-Goals:**

- No music/speech classification (audio is always assumed speech).
- No changes to `--stream`, `--download-only`, `--correct-run` semantics.
- No text support in streaming mode (batch-only).
- No concept-map wiring (separate TODO idea).

## Decisions

### 1. Triage is a stage inside `run_first_three_steps`, before step 0

A new module `triage.py` classifies the input and returns `(kind, tags)`. It runs
first in `run_first_three_steps`; the CLI prints the tags. Tags are written to a
`triage.json` in the run directory (dedicated file, not a `run_summary.json`
section: it exists before the run completes, and consumers read one artifact).

*Alternative considered*: classify in `cli.py` only — rejected, because the
frontend and any future caller go through the same pipeline entry and would
have to duplicate the logic.

### 2. URL probe: yt-dlp metadata first, then bounded text fetch

For URLs: ask yt-dlp for metadata without downloading (`process=False`).
Recognized media site → media path unchanged. Otherwise, fetch with a plain
HTTP GET (size-capped, e.g. first few MB) and sniff: HTML content-type/magic →
web-page text; otherwise treat the body as plain text. Only if both fail,
report triage failure.

*Alternatives considered*: HEAD + Content-Type alone — unreliable (YouTube
pages are HTML, media needs yt-dlp regardless); download-everything-then-sort
— wasteful for multi-hundred-MB videos.

### 3. Local sniffing: extension first, magic bytes second, error otherwise

Known text extensions (`.txt`, `.srt`, `.vtt`, `.md`) → text; known audio/video
extensions → media; unknown extension → read leading bytes for a magic-byte
check; still unknown → triage failure with a clear message (never guess into a
multi-hour STT run).

### 4. Text parsing tiers live in a new `text_ingest.py`

- **Structured** (`.srt`, `.vtt`): small hand-written deterministic parsers —
  these formats are trivial and stable; a dependency would be overkill.
- **HTML**: `trafilatura` for readable-text extraction (battle-tested against
  nav/boilerplate). *Alternative*: BeautifulSoup + manual extraction — fewer
  deps, more fragile against real-world pages.
- **Prose**: one LLM call via the existing `llm_client` returning JSON turns
  (`[{speaker, text}, ...]`); monologue → constant label. Best-effort: any
  failure or unparseable output → constant label for the whole document, and
  the degradation is recorded in the run's steps metadata (mirrors the
  diarization-degradation pattern).

Text turns enter the pipeline at turn formation: cleaning and summarization are
shared code, untouched.

### 5. `Turn` timings become `float | None`

`start_seconds`/`end_seconds` are optional in `schemas.Turn`; audio paths always
populate them. Consumers guard on `None`: frontend hides timestamps and the
media panel for text runs; `--correct-run` is unaffected (it rewrites text
only). *Alternative*: synthesized zero timings — rejected, it puts fake data in
every artifact and the UI (see discussion).

### 6. Diarization default flips to `enabled: true`

Config-only change; the degradation path already exists. README's diarization
setup section (extra install + HF conditions) becomes the required path for
diarized output; a run without the extra still completes, unattributed.

## Risks / Trade-offs

- [yt-dlp probe misclassifies an unusual site] → fallback text fetch still
  applies, and a total failure reports triage explicitly instead of hanging in
  STT.
- [LLM prose inference is inconsistent on long documents] → bounded by the
  existing cleaner chunking approach; degradation to a single label is recorded,
  never silent.
- [trafilatura adds a dependency] → pure-Python, small; acceptable versus
  hand-rolled extraction fragility.
- [Nullable timings ripple through frontend/correct-run] → blast radius is
  small and mechanical; audio runs are untouched, so regressions are
  detectable by the existing test suite.
- [Diarization-on-by-default surprises users without the extra] → runs degrade
  with a visible `detection_status: unavailable` and the README explains the
  setup; no silent failure.

## Migration Plan

No data migration. Existing run directories are unaffected (their turns keep
timings). Rollback = revert the config default and the entry routing; the
schema change is backward-compatible for audio runs.
