# Tasks

## 1. Setup

- [x] 1.1 Add a `frontend` optional-dependency group (`fastapi`, `uvicorn`) to
  `pyproject.toml`; verify `uv sync --extra frontend` succeeds and the deps
  import
- [x] 1.2 Create `frontend/server.py` (FastAPI app, loopback bind,
  `GET /api/health`) and `frontend/static/` placeholder; verify the server
  starts and `/api/health` responds

## 2. Run browsing API

- [x] 2.1 Implement `GET /api/runs` (list run dirs with id, summary presence,
  audio presence) and `GET /api/runs/{id}/turns` (cleaned turns, falling back
  to raw turns with a source label); mount `data/runs/` as static media;
  verify with tests against fixture run dirs (both fallback paths, range
  request on media)

## 3. Launch and status API

- [x] 3.1 Implement `POST /api/runs` (invoke the CLI as a subprocess, one run
  at a time, snapshot run dirs for attribution) and `GET /api/status`
  (process alive, stdout tail, discovered run dir, completion via
  `run_summary.json`); verify with tests using a stub CLI script that creates
  a run dir and writes `run_summary.json` (launch, concurrent-launch
  rejection, completion, failure exit)

## 4. Speaker correction API

- [x] 4.1 Implement `POST /api/runs/{id}/correct` (invoke
  `--correct-run --merge OLD=NEW` via subprocess, surface CLI errors); verify
  with a test on a temp run dir asserting `02_cleaned_turns.json` and
  `speaker_overrides.json` change and an invalid merge returns an error

## 5. Static UI

- [x] 5.1 Build `frontend/static/index.html` + `app.js` + `style.css`: launch
  form (file/URL, language, roster, stream toggle), run list with status
  polling, inspector with audio player + transcript panels synchronized both
  ways (click-to-seek, highlight-on-`timeupdate`), source-URL link for
  session-launched URL runs, and a speaker-merge control wired to the correct
  endpoint; verify by loading the UI against a fixture run and exercising
  both sync directions and a merge

## 6. Integration and docs

- [x] 6.1 End-to-end smoke: start the server, launch a real short sample
  through the UI, watch status, inspect the finished run with synced
  panels; verify the run directory contains the expected artifacts and the
  CLI remains independently usable
- [x] 6.2 Add a README section covering installing the frontend extra,
  starting the server, the localhost/single-run constraints, and the
  `uv sync` extra-stripping caveat; verify the documented commands run as
  written

## 7. Inspection UX refinements (post-review feedback)

- [x] 7.1 Stack the inspector panels vertically (audio player above, full-width
  transcript below); verify the layout renders as a single column
- [x] 7.2 Pause transcript auto-scroll while the user scrolls manually,
  resuming on a turn click or after idle; verify via headless-browser check
  that manual scrolling is not fought by the highlight auto-scroll

## 8. Tabbed navigation

- [x] 8.1 Restructure the UI into tabs ("Launch a run", "Completed runs",
  "Inspecting <run>") with an extensible tab bar; opening a run switches to
  the inspect tab; verify via headless-browser check that tabs switch and the
  inspector opens in its tab
