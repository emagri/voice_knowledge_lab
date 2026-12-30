# Proposal

## Why

The frontend has rough edges that make everyday use clumsy: the audio
player is dead for local-file runs (only URL runs produce `00_audio.mp3`),
diarization cannot be toggled from the UI because the CLI has no flag for
it, the transcription-engine default ignores whether TinyASR is actually
installed, and the run status panel shows raw stdout instead of what the
user actually needs: the parameters in effect, the CLI command, the triage
decision, and step-by-step progress with timings.

## What Changes

- **Local audio runs get a playable artifact**: the batch pipeline copies a
  local media input into the run directory as `00_audio.<original-extension>`
  (verbatim, no transcode), so the inspector's audio player and the run-list
  audio flag work for every media run, not just URL runs.
- **Diarization toggle**: new batch-mode CLI option (`--diarization on/off`,
  overriding the config's `diarization.enabled`); the frontend gains a
  Diarization On/Off combo, defaulting to On when the diarization
  dependencies are importable in the environment and Off (disabled) when not.
- **Engine default follows availability**: the frontend's Transcription
  engine combo defaults to TinyASR when `tinyasr` imports, otherwise
  faster-whisper, and is disabled when TinyASR is unavailable.
- **Richer run status**: after launch the status panel shows the user's
  parameters, the exact CLI command, the triage decision (from
  `triage.json`), and a per-step progress view: the pipeline writes a
  `progress.json` artifact as steps start/finish; the frontend renders each
  step's state and, on completion, its duration; total duration at the end.

## Capabilities

### New Capabilities

(none)

### Modified Capabilities

- `batch-pipeline`: artifact persistence extends to local media inputs
  (`00_audio.<ext>` copy); new batch CLI diarization option; new
  `progress.json` step-progress artifact.
- `frontend-app`: guided launch gains the diarization combo and an
  availability-driven engine default; progress reporting is upgraded from
  stdout tail to parameters/command/triage/steps; inspection's media panel
  plays the run's audio artifact for all media runs.

## Impact

- `src/voice_knowledge_lab/pipeline.py` (input copy, progress writing),
  `cli.py` (new `--diarization` option, mode table),
  `frontend/server.py` (availability probes via subprocess, diarization
  flag in argv, triage/progress in `/api/status`),
  `frontend/static/` (combos, status panel rendering).
- No new dependencies; availability probes reuse the optional extras
  (`diarization`, `tinyasr`) already documented in the README.
- Existing runs keep working: old run directories simply lack
  `progress.json`, and the frontend degrades gracefully.