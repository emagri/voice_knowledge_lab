# Design

## Context

See proposal.md — Why. Current state: `stt.py` builds a faster-whisper
`WhisperModel` and transcribes in VAD-snapped 180s slices (a hardening fix for
global-normalization preamble loss); `incremental_stt.py` already accepts any
object with a faster-whisper-shaped `transcribe`; downstream stages consume
`BatchSttResult` (segments + `WordTiming`). The diarizer imports
`faster_whisper.audio.decode_audio` directly. The frontend couples to the CLI
through argv only (frontend-app spec). `av` is pinned `>=11,<19` with no
documented reason; tinyasr-python 0.2.0 requires `av>=19,<20`, Python >=3.12
(project: 3.13), and ships Linux x86-64 / macOS arm64 wheels.

## Goals / Non-Goals

**Goals:**
- One engine boundary both engines satisfy; downstream stages untouched.
- TinyASR as optional extra with graceful absence; whisper remains default.
- Spike gate: TinyASR becomes default only after real-recording validation.

**Non-Goals:**
- Streaming engine substitution (binding 5-min session cap unresolved).
- Cleaner-stage scope changes; summary re-run on engine change.
- tinylid auto-language-detection integration (future convenience).

## Decisions

1. **Engine registry in `stt.py`**: a small factory
   `build_stt_engine(config) -> engine` where the engine exposes
   `transcribe(audio_path, language) -> BatchSttResult`. The faster-whisper
   engine keeps the existing slice machinery verbatim; the TinyASR engine
   wraps the tinyasr-python file API and maps piece/word JSON onto
   `SttSegment`/`WordTiming`. Alternative considered — one engine class with
   an internal branch — rejected: the two engines' long-file strategies
   (VAD-sliced independent calls vs chunked sliding-window full-context pass)
   share nothing but the output contract.

2. **Selection**: `--stt-engine {faster-whisper,tinyasr}` overrides
   `stt.engine` config default; rejected in stream/download modes via the
   existing mode-validation path (project rule: no silent ignoring). Engine
   name recorded in `run_summary.json` for provenance, mirroring run mode.

3. **Packaging**: optional extra `tinyasr = ["tinyasr>=0.2,<0.3"]` with lazy
   import inside the TinyASR adapter (same pattern as the diarizer extra);
   selecting it without the extra fails naming the extra and the install
   command. `av` bumped to `>=19,<20` project-wide (tinyasr-python requires
   it). Spike finding: av 19 removed `metadata_errors`, which faster-whisper
   1.2.1's `decode_audio` passes to `av.open` — so the project must own
   decoding: `audio_io.py` (currently an empty placeholder) gains an av-based
   decoder (16 kHz mono float32) and `stt.py`/`diarizer.py` switch to it,
   leaving faster-whisper untouched by `av` at runtime. The full test suite
   gates the bump; a decode test covers the new path. Alternative — keeping
   both av ranges via two environments — rejected as unworkable with a single
   venv; monkey-patching `av.open` rejected as fragile.

4. **Language**: `stt.tinyasr.language` defaults to `it`; the binding resolves
   language → pack (`en-es-it-pt` by default). Local/air-gapped support via
   `stt.tinyasr.local_model_dir` (pack + VAD files), mirroring the existing
   "local directory path" support for whisper models; offline mode passes
   through to the binding.

5. **Long-file strategy**: the TinyASR engine does NOT reuse the 180s slice
   machinery — its file API's bounded sliding-window full-context pass with
   built-in Silero VAD addresses the preamble-loss class by design. The spike
   (task 1.2) re-validates quiet-preamble behavior on a long dynamic recording
   before TinyASR becomes default; faster-whisper slicing stays untouched.

6. **Frontend**: engine `<select>` in the fixed-input launch form (batch
   only), default faster-whisper; `server.py` forwards the flag; hidden and
   unsent for stream/download per the modified frontend-app requirement.

## Risks / Trade-offs

- [Binding maturity: tinyasr-python is v0.2.0, third-party] → pin
  `>=0.2,<0.3`; optional extra isolates blast radius; whisper stays default
  until the spike passes.
- [`av` bump breaks an decode path used by diarizer/audio_io] → run full
  suite + decode smoke before merge; diarizer's `decode_audio` import is
  unchanged by this change (only the version range moves).
- [Preamble-loss regression on long dynamic recordings] → explicit spike task
  on a real recording; default stays faster-whisper unless it passes.
- [Italian proper nouns worse than whisper-small on user audio] → spike
  eyeball; context-biasing (title/participant names) available as a follow-up.
- [Word-timestamp shape mismatch (pieces vs whisper word tokens)] → adapter
  maps to `WordTiming`; turns.py compatibility covered by tests.
- [In-house decoder diverges from faster-whisper decode semantics
  (resampling, mono mix, normalization)] → match the behavior; test on
  fixture audio; the spike re-runs both engines end-to-end on the same file.

## Migration Plan

Additive: no existing run behavior changes until `stt.engine` is switched.
Rollback = revert the flag default / remove the extra; run artifacts and
downstream stages are engine-agnostic by contract.

## Open Questions

- Does tinyasr-python expose tinylid for auto language detection? (future
  convenience only; does not change this change's specs or tasks)
- Is the 5-minute streaming session cap binding-specific or inherent?
  (gates the future streaming substitution change, not this one)
