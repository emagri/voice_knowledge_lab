# Tasks

## 1. Spike: validate TinyASR on real recordings

- [x] 1.1 Install the `tinyasr` extra in the venv; confirm wheels install, the `av>=19,<20` bump resolves, and the full test suite passes with the bump
- [x] 1.2 Run the `en-es-it-pt` pack on a real long, dynamic, multi-speaker Italian recording: compare wall-clock time and transcript against the current whisper-small output; eyeball proper nouns and quiet-preamble behavior
- [x] 1.3 Record spike findings in the change directory and decide the default-switch gate (TinyASR becomes default only if 1.2 passes)

## 2. Dependency decoupling: in-house audio decoder

- [x] 2.1 Implement the av-based decoder in `audio_io.py` (16 kHz mono float32, matching `faster_whisper.audio.decode_audio` semantics: decode, resample, mono mix, float range)
- [x] 2.2 Switch `stt.py` and `diarizer.py` to the in-house decoder; remove the `faster_whisper.audio` imports
- [x] 2.3 Tests: in-house decoder on fixture audio (sample rate, mono, float32, duration) and stt/diarizer decode-path usage

## 3. Backend: engine registry and TinyASR adapter

- [x] 3.1 Add the engine factory/boundary in `stt.py` and move the existing faster-whisper path behind it without behavior change
- [x] 3.2 Implement the TinyASR adapter: file API → `BatchSttResult`, pieces/words → `SttSegment`/`WordTiming`, language → pack resolution, offline/local-model support, clear error when the extra is missing
- [x] 3.3 Add `--stt-engine` with accepted values, config default `stt.engine`, and rejection in stream/download modes
- [x] 3.4 Record the engine used in `run_summary.json`
- [x] 3.5 Add config schema: `stt.engine`, `stt.tinyasr.language` (default `it`), `stt.tinyasr.local_model_dir`
- [x] 3.6 Update `pyproject.toml`: `tinyasr` optional extra (pinned `>=0.2,<0.3`) and `av>=19,<20`
- [x] 3.7 Tests: adapter output mapping, flag validation, stream-mode rejection, missing-extra error, engine recorded in run summary

## 4. Frontend: engine control

- [x] 4.1 Add the engine select to the fixed-input launch form (batch only, default faster-whisper); forward the flag from `server.py`; hidden and unsent for stream/download
- [x] 4.2 Manual check: batch launch with each engine; stream/download forms hide the control

## 5. Documentation

- [x] 5.1 README: extra install (`uv sync --extra tinyasr` / `uv run --extra tinyasr`), first-use model download and cache, offline/local model files, `--stt-engine` usage and batch-only scope

## Workflow follow-up

- If the spike passes and the team agrees, flip `stt.engine` default to `tinyasr` in a follow-up change (not this one)
- Revisit streaming substitution once the 5-minute session-cap question is answered
