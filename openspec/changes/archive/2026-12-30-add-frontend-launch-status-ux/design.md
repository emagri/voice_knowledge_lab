# Design

## Context

See proposal.md - Why. Current-state facts that shape the approach:

- The frontend couples to the CLI only through subprocess argv and run
  directory artifacts (frontend-app spec); `frontend/server.py` must not
  import `voice_knowledge_lab`.
- `00_audio.mp3` is written only for URL inputs (pipeline step 0); local
  media runs have no audio artifact, so the inspector player and the run
  list's audio flag are dead for them.
- Diarization is config-only (`diarization.enabled`); the CLI has no flag.
- TinyASR exists as `--stt-engine tinyasr`; availability is an import check
  (`uv sync --extra tinyasr`). Diarization needs torch + pyannote plus an
  HF-token-gated model; the pipeline already degrades when unavailable.
- The CLI prints ad-hoc stdout lines; stdout through a pipe is block
  buffered, so it is a poor progress signal.
- `POST /api/runs` already returns the built `cmd`; the frontend ignores it.
- `triage.json` is the first artifact written in every batch run.

## Goals / Non-Goals

**Goals:**
- Every media run has a playable audio artifact in its run directory.
- Diarization and engine defaults in the UI reflect what the environment
  can actually run.
- Run status shows parameters, command, triage decision, and live per-step
  progress with durations.

**Non-Goals:**
- Progress reporting for the streaming pipeline (long-running, lag-based;
  it keeps stdout-only status for now).
- HF-token checking for diarization availability (import check only; the
  pipeline's graceful degradation already covers missing credentials).
- Transcoding or normalizing local inputs.
- Multi-run status (the server remains single-active-run).

## Decisions

### D1: Copy local inputs verbatim with the original extension
`shutil.copy2` of the input to `run_dir/00_audio<suffix>` right after
triage classifies the input as media (mirroring where URL resolution
happens: triage first, then the audio artifact, then STT). User decision:
copy over serving originals through a new endpoint — runs stay portable
and the existing `/media` mount works unchanged. Alternative rejected:
transcode everything to `00_audio.mp3` (degrades review playback, costs
CPU, and re-encodes mp3s for nothing).

### D2: `--diarization {on,off}`, batch mode only
New CLI option added to `MODE_TABLE["batch"]["options"]`; stream and
download reject it via the existing mode validation. It threads an
override (`bool | None`) into `run_first_three_steps`, replacing
`diarization.enabled` from the config when not None. The frontend always
sends it for batch launches (the combo is only visible then). Alternative
rejected: `--no-diarization` boolean flag — the explicit on/off form
matches the UI combo and avoids default-value ambiguity.

### D3: Availability probes are cached subprocess checks
At server startup, probe each extra once with
`[sys.executable, "-c", "import tinyasr"]` and
`[sys.executable, "-c", "import torch, pyannote.audio"]`, caching the
boolean results. A new `GET /api/env` returns `{tinyasr, diarization}`;
the launch form reads it to set defaults and disabled states. This keeps
the no-import rule (subprocess, not `importlib` in-process) and avoids
probing per page load. Probes run at startup only: the server's
environment does not change while it runs.

### D4: `progress.json` as the step-progress contract
The pipeline writes `run_dir/progress.json` (atomic: write temp + rename)
each time a step starts or finishes:

```json
{"steps": [
  {"name": "triage",  "state": "done",    "seconds": 0.2},
  {"name": "copy",    "state": "done",    "seconds": 0.1},
  {"name": "stt",     "state": "running", "seconds": null},
  {"name": "diarization", "state": "pending", "seconds": null},
  {"name": "clean",   "state": "pending", "seconds": null},
  {"name": "summarize", "state": "pending", "seconds": null}
]}
```

Media runs list `copy` (local) or `resolve` (URL) instead of the other;
text runs list `text_ingest` and omit diarization. Failed steps are
recorded with state `failed` before the exception propagates. The server
reads the file in `/api/status` (already polling); the frontend renders
the list. Alternative rejected: parsing stdout lines — fragile and
latency-bound by pipe buffering.

### D5: Status payload carries launch facts
`/api/status` gains `parameters` (the launch request), `command` (built
argv, also returned by `POST /api/runs`), `triage` (parsed `triage.json`
from the discovered run dir, null until it exists), and `progress` (the
parsed `progress.json`, null for old runs). Old run directories without
these files degrade to today's stdout tail.

### D6: Audio artifact discovery by glob
The run-list endpoint and the turns endpoint report the audio artifact
name by globbing `00_audio.*` in the run dir; the player uses it instead
of the hardcoded `00_audio.mp3`. Text runs (no match) keep no media panel.

## Risks / Trade-offs

- [Copying large inputs doubles disk use per run] → Acceptable for a local
  single-user lab; run directories are user-managed and deletable.
- [Import-check probes say "available" while diarization still fails on a
  missing HF token] → The pipeline's existing graceful degradation
  (detection_status "unavailable") covers it; the combo reflects
  installability, which is what the user asked for.
- [progress.json write frequency (per step transition) is negligible, but
  a crash between write and rename could leave a stale file] → Atomic
  rename; consumers treat unparseable content as absent.
- [Single active run means status shows only the latest launch] → Unchanged
  from today; out of scope.

## Migration Plan

No migration: new artifacts are additive, old runs simply lack them, and
the CLI flag is optional. Rollback is reverting the change; no data
format is altered.