# Diagnosis: batch STT silently drops quiet content on long files

**Change:** harden-batch-pipeline · **Found during:** task 5.1 end-to-end verification
**Status:** root cause confirmed empirically; fix implemented in task 6.1

## What happened

The end-to-end verification run (task 5.1) on `data/samples/acidbath_garson_jf.mp3`
(27.7 min) produced all four artifacts, and the cleaning/summarization steps behaved
correctly. But the raw transcript was **missing the first ~21 seconds of audio** — the
LibriVox preamble ("Acid Bath by … This is a LibriVox recording …"). The story itself
and the outro were transcribed completely. The loss was completely silent: no error,
no warning, no missing artifact — the run "succeeded" with incomplete input.

The same defect was independently reproduced by the user on the same file; both runs
produced byte-identical transcripts (the bug is deterministic, not flaky).

## Root cause

Chain of events inside faster-whisper 1.2.1's non-batched VAD path
(`WhisperModel.transcribe(..., vad_filter=True)`), which is what `stt.py` calls:

1. **VAD concatenation.** Silero VAD detects 3 speech regions in the file:
   preamble `[1.97 → 19.63s]`, story `[21.10s → 27:12.59]`, outro `[27:17.0 → 27:35.7]`.
   `collect_chunks(..., max_duration=inf)` concatenates them into a **single 1647.9s
   array** with all silences removed. (VAD itself worked correctly here — it detected
   the preamble in every run.)

2. **Global normalization.** `FeatureExtractor.__call__` computes the log-mel
   spectrogram of that *entire* array and applies a dynamic-range floor relative to the
   **global maximum**:

   ```python
   log_spec = np.maximum(log_spec, log_spec.max() - 8.0)
   ```

   This is the only normalization step, and it is not per-window: every frame of a
   27-minute file is normalized against the loudest moment of the whole file.

3. **The distortion.** The global max (1.52) occurs at **t = 1047.8s** — a loud
   passage ~17.5 minutes into the story. The preamble is *quiet* speech, so its
   spectrogram values are clamped against a floor **1.5 log units (≈15 dB) higher**
   than they would be with local normalization. Measured: **36.6% of the preamble
   region's spectral values get flattened** in the full-file extraction, versus 1.7%
   when the same audio is extracted on its own.

4. **The drop.** The first 30s decode window (preamble + story opening) receives these
   distorted features; the beam search emits only the story text. The preamble is gone
   before any of our code sees it.

### Why it looked length-dependent / intermittent

A short file (e.g. the 2-minute test cut) has its own loud max *within* the cut, so
normalization is effectively local and the preamble survives. The bug only manifests
when a file contains a much louder passage far away from quiet content — i.e. long
recordings with dynamic speech. That is exactly the batch pipeline's target scenario.

### Why the streaming pipeline is unaffected

`streaming_pipeline.py` passes `SpeechToTextEngine(...).model` (the raw faster-whisper
model) to `IncrementalTranscriber`, which transcribes each ≤30s chunk as an independent
array. Every chunk gets its own normalization context, so the distortion cannot occur.
The defect is specific to the batch path's whole-file call.

## Considerations and ruled-out alternatives

- **`BatchedInferencePipeline`** (faster-whisper's batched path): extracts features
  *per ≤30s chunk* → local normalization → **it does keep the preamble** (verified on
  the full file). **But rejected**: its more aggressive VAD
  (`min_silence_duration_ms=160`) trims soft speech and it *also* silently loses
  content on this file — the first half of the outro ("This is the end of Acid Bath …
  public domain", ~10s) is missing from its output (it keeps 17.6s less audio overall).
  Trading one silent loss for another is not a fix.
- **Disabling VAD (`vad_filter=False`)**: does not help — features are still extracted
  from the whole array, so the global-normalization distortion remains.
- **Patching/monkey-patching the feature extractor** to normalize per window: fixes the
  root cause but hacks a third-party library from application code; fragile across
  faster-whisper versions. Rejected.
- **Fixed-length slices with overlap + timestamp dedup**: avoids the normalization
  problem, but slice boundaries can fall mid-sentence; with overlap-based dedup the
  boundary sentence ends up either duplicated or truncated depending on the dedup rule.
  Rejected in favor of cutting at actual silences (below).

## The fix (task 6.1) and its motivation

`SpeechToTextEngine.transcribe` now:

1. Decodes the file once (`decode_audio`, 16 kHz mono).
2. Runs a cheap VAD pass purely to find **silence gaps**.
3. Splits the audio at target boundaries (`stt.slice_seconds`, default 180s), snapping
   each boundary to the **midpoint of the nearest VAD silence gap within ±8s**
   (falling back to the exact target when no gap is nearby). Cutting inside silences
   means no word is ever split across a slice, so **no overlap, no dedup, no boundary
   artifacts** are needed.
4. Transcribes each slice as an **independent array** via
   `model.transcribe(slice, vad_filter=True, language=...)`:
   - normalization becomes local to the slice → the root cause is gone;
   - the per-slice VAD keeps the current path's gentle behavior
     (`min_silence_duration_ms=2000`), which preserved the story and outro intact;
   - temperature fallback for hard segments is retained (unlike the batched pipeline).
5. Concatenates the slice texts and returns the same `StepResult` shape as before
   (language metadata from the first slice; elapsed = total wall time).

Files shorter than one slice take a single `transcribe` call — behavior is unchanged
for short inputs, and the streaming path is untouched (it never calls
`SpeechToTextEngine.transcribe`).

**Motivation summary:** the change's goal is that a 30-minute recording completes
*correctly*. The design explicitly assumed "faster-whisper handles whole files fine" —
this incident falsifies that assumption: on dynamic long recordings it silently drops
quiet content. Slicing restores the per-window normalization behavior of original
Whisper while keeping everything else (VAD filtering, fallback decoding, interface)
exactly as the batch pipeline had it.

## Verification

- Unit tests (`tests/test_stt_slicing.py`): single-call path for short files,
  slice splitting at VAD silences, fallback cut when no silence is near, empty audio,
  language pass-through, shipped-config key.
- Re-run of the 5.1 end-to-end pipeline on the same 27.7-min file (task 6.3): the raw
  transcript must now start with the preamble and still contain the complete story and
  outro.
