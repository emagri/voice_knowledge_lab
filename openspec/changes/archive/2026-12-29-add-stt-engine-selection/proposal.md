# Proposal

## Why

The batch STT stage is fixed to faster-whisper `small` int8. Telegram's TinyASR
(Rust, INT4 Zipformer/Zapformer) is several times faster on CPU, has better
Italian WER than whisper-small (FLEURS 4.9 vs ~10-13; Common Voice 17 7.5 vs
~18-20), and downloads ~31 MiB instead of ~460 MiB — but it has different
semantics (one language per recognition, explicit language pack). Users should
be able to choose the engine per run, keep whisper as a known-good fallback,
and validate the tradeoff on their own recordings before either becomes the
default.

## What Changes

- Add a selectable transcription engine for **batch mode**: `--stt-engine
  faster-whisper|tinyasr` CLI flag with an `stt.engine` config default;
  faster-whisper remains the default until a spike validates TinyASR on real
  recordings.
- Add TinyASR as an **optional dependency extra** (`tinyasr`), mirroring the
  `diarization` extra pattern, and bump `av` to `>=19` project-wide
  (tinyasr-python requires `av>=19,<20`; the current `<19` pin has no
  documented reason).
- Engine-specific language semantics: TinyASR recognizes exactly one language
  per run — default language pack `en-es-it-pt`; a user-specified language
  resolves to its pack and is downloaded once on first use into a
  checksum-verified cache (offline mode and explicit local file paths
  supported). faster-whisper keeps its auto-detect behavior.
- Frontend: an engine control in guided launch, **batch mode only**; hidden in
  stream and download modes.
- Streaming mode is unchanged (stays on faster-whisper) until the TinyASR
  streaming binding's 5-minute session cap is resolved.

Out of scope: streaming engine substitution; shrinking the cleaning stage;
re-running summaries when the engine changes.

## Capabilities

### New Capabilities

- `stt-engines`: selectable batch transcription engine — engine registry and
  CLI/config selection, per-engine language semantics, model acquisition and
  caching, optional-dependency packaging.

### Modified Capabilities

- `frontend-app`: "Guided launch" gains a transcription-engine control for
  batch mode (hidden for stream and download modes).

## Impact

- `src/voice_knowledge_lab/stt.py` (engine adapter boundary), `cli.py`
  (`--stt-engine`), config schema (`stt.engine`, TinyASR section),
  `pyproject.toml` (optional extra + `av` bump), `frontend/server.py` and
  `frontend/static/app.js` (launch control), README (extra install, model
  download).
- New optional runtime dependency: `tinyasr` (GPL-3.0-or-later; compatible —
  this repo is already GPL-3.0).
- Spike risks to validate before TinyASR becomes default: speed on the target
  CPU, Italian proper nouns, and long dynamic-recording behavior (the
  slice-local normalization fix in `stt.py` was faster-whisper-specific).
