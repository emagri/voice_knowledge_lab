# Design

## Context

See proposal.md - Why. Current state that shapes the approach:

- The CLI (`voice-knowledge-lab`, argparse) writes every run to
  `data/runs/<timestamp>/`: `00_audio.mp3`, `01_raw_turns.jsonl`,
  `02_cleaned_turns.json`, optional `diarization.json`, `03_summary.md`,
  `run_summary.json` (written last — the completion signal). `run_summary.json`
  carries `audio_path`, `raw_turns`, `cleaned_turns`, `summary`,
  `timings_seconds`, `speaker_attribution`, `steps`.
- URL inputs are resolved to a 16 kHz mono MP3 (`media_resolver`); no video or
  source URL is persisted in run artifacts. The media panel is therefore
  always an audio player; the source URL lives only in the launching session.
- Post-hoc speaker correction already exists as
  `--correct-run <RUN_DIR> --merge OLD=NEW` (idempotent, no model calls).
- The project uses `uv` with a local `.venv`; Python >= 3.13.

## Goals / Non-Goals

**Goals:**

- A localhost web UI that launches, follows, inspects, and speaker-corrects
  runs, with zero changes to the CLI backend.
- A contract the frontend honors mechanically: subprocess + run-directory
  artifacts only; never imports `voice_knowledge_lab`; never writes run files.

**Non-Goals:**

- Auth, multi-user, remote access, concurrent runs.
- Video playback (backend persists audio only).
- Post-hoc operations beyond speaker correction (no re-clean, re-summarize,
  text editing).
- Replacing the CLI; both interfaces remain first-class.

## Decisions

1. **FastAPI server as a standalone script in `frontend/`, dependencies as an
   optional extra in the root `pyproject.toml`** (`frontend = ["fastapi",
   "uvicorn"]`). One `uv sync --extra frontend`, one venv, no separate
   Node/Python toolchain. Alternative considered: a fully separate project
   directory with its own `pyproject.toml` — rejected: two dependency sets to
   keep in sync for a ~500-line server.
2. **Run discovery by watching the runs directory.** On launch the server
   snapshots existing run dirs; the first new directory that appears is the
   launched run (the pipeline creates it in step 0). stdout is captured per
   process for status lines. Alternative: parsing "Saved artifacts to:" from
   stdout — rejected: only available at the end, too late for progress.
3. **Media served via a Starlette `StaticFiles` mount** over `data/runs/`,
   which handles HTTP range requests for audio seeking. Turn data served as
   JSON via a small API that parses `02_cleaned_turns.json` (falling back to
   `01_raw_turns.jsonl` when cleaning hasn't run).
4. **Progress via polling.** The UI polls a status endpoint (process alive,
   captured stdout tail, run dir discovered, `run_summary.json` present)
   every ~1s. Alternative: WebSocket/SSE — rejected: polling is simpler and
   ample for a single-user local tool.
5. **Vanilla JS static UI** (one `index.html`, `app.js`, `style.css`). The
   three views (launch form, run list + status, inspector with audio +
   transcript panels) don't justify a framework. Sync logic: transcript click
   → `audio.currentTime = turn.start_seconds`; `timeupdate` → highlight the
   active turn and scroll it into view.
6. **Source URL kept client-side only.** The launch form remembers the URL it
   submitted (session memory) and shows a link on that run's inspector. No
   backend persistence (would violate the no-backend-changes constraint).

## Risks / Trade-offs

- [Run-dir attribution race: two launches overlap] → v1 allows one run at a
  time; the server rejects a launch while one is active.
- [stdout tail lost if the server restarts mid-run] → status degrades to
  "run dir discovered / summary present"; acceptable for a local tool.
- [`StaticFiles` mount exposes all of `data/runs/` over localhost] → fine for
  single-user localhost scope; documented as a constraint.
- [`uv sync` without `--extra frontend` removes frontend deps (same trap as
  the diarization extra, per README)] → documented in the README section.
- [Cleaned turns may lag raw turns during streaming runs] → inspector falls
  back to raw turns; UI labels which file it rendered.

## Migration Plan

None: additive change. Rollback = delete `frontend/` and the extra.

## Open Questions

None that change the specs, approach, or task breakdown.
