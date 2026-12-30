# Tasks

## 1. Pipeline: audio copy and progress artifact

- [x] 1.1 Copy local media inputs to `run_dir/00_audio<suffix>` (verbatim, after triage, before STT); text runs copy nothing
- [x] 1.2 Add `progress.json` writing (atomic temp+rename) with per-step state and seconds; step lists for media and text runs; mark failed/skipped steps
- [x] 1.3 Thread a `diarization` override (`on`/`off`/None) through `run_first_three_steps` into the diarization decision

## 2. CLI: diarization toggle

- [x] 2.1 Add `--diarization {on,off}` to `MODE_TABLE["batch"]["options"]` and argparse; wire the override into the batch pipeline call
- [x] 2.2 Verify stream/download modes reject the flag via existing mode validation

## 3. Frontend server: env probe, argv, status payload

- [x] 3.1 Add startup availability probes (subprocess `import` checks for tinyasr and torch+pyannote.audio) and `GET /api/env`
- [x] 3.2 Accept `diarization` in `LaunchRequest`, append `--diarization` to batch argv, store parameters/command in launch state
- [x] 3.3 Extend `GET /api/status` with `parameters`, `command`, `triage` (from `triage.json`), and `progress` (from `progress.json`, null when absent)
- [x] 3.4 Report the audio artifact name by globbing `00_audio.*` in the runs list and turns endpoints; set the player src from it

## 4. Frontend UI: combos and status view

- [x] 4.1 Add the Diarization On/Off combo (batch mode only, per `MODE_CONTROLS`); read `/api/env` to set defaults and disabled states for both diarization and engine combos; send the diarization selection on batch launch
- [x] 4.2 Rework the run status panel: parameters, CLI command, triage decision, per-step progress list with durations and total; keep the stdout tail; degrade gracefully when `progress.json` is absent

## 5. Tests and verification

- [x] 5.1 Pipeline tests: local mp3/wav copy (byte-identical, extension preserved), text run has no audio artifact, progress.json states/durations, diarization override on/off
- [x] 5.2 CLI tests: `--diarization` accepted in batch, rejected in stream/download, invalid value errors
- [x] 5.3 Server tests: `/api/env` shape, status payload fields, audio glob for local vs URL vs text runs
- [x] 5.4 Manual check: launch a local mp3 run in the browser — player works, status shows parameters/command/triage/progress, diarization combo reflects availability