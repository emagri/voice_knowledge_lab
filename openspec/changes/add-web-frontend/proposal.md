# Proposal

## Why

The project is a CLI with no guided way to choose options, observe a run's
progress, or inspect and correct its outputs. A local web frontend would make
the pipeline usable without memorizing flags, and would make the
transcript-audio relationship (synchronized playback and click-to-seek)
visible, which a terminal cannot render.

## What Changes

- Add a new `frontend/` application: a localhost-only FastAPI server serving a
  static web UI. It is a separate, self-contained application that couples to
  the CLI only through its argv interface and the run-directory artifacts.
- The UI offers three functions:
  1. **Launch**: guide the user through input and options, invoke
     `voice-knowledge-lab` as a subprocess with the corresponding flags.
  2. **Follow**: stream CLI stdout and run-directory signals as status
     messages while a run is in progress.
  3. **Inspect**: browse existing runs in `data/runs/` with two synchronized
     panels — an audio player and a transcript panel; clicking a position in
     either panel seeks/highlights the corresponding position in the other.
     (The backend persists only audio for every run, including URL sources;
     for runs launched from a URL in the same session, the UI offers a link
     to the original source.)
- Post-hoc management is limited to speaker corrections, performed through the
  existing `--correct-run --merge` CLI flags (the frontend never writes run
  artifacts itself).
- No changes to the CLI backend, its flags, or its artifact formats.

## Capabilities

### New Capabilities

- `frontend-app`: the local web frontend and its contract with the CLI —
  launching runs, following their progress, inspecting outputs with
  synchronized media/transcript panels, and applying speaker corrections.

### Modified Capabilities

<!-- None: the CLI backend's behavior, flags, and artifact formats are unchanged. -->

## Impact

- New `frontend/` directory with its own tooling (Python FastAPI server,
  static HTML/JS); `pyproject.toml` gains a frontend dependency group or the
  frontend declares its own dependencies.
- No backend code changes; no changes to existing specs or run artifacts.
- Runtime scope: localhost, single user, one run at a time.
