# Spike findings: TinyASR `en-es-it-pt` vs faster-whisper `small` int8

**Audio:** `data/samples/Il_brumale_Carduccian_Dannunziano.mp3` — 12.5 min,
Italian radio broadcast (multi-voice), dynamic levels. Language `it`.
**Date:** 2026-12-29. Raw artifacts: `spike_timing.json`,
`spike_tinyasr_words.json`, `spike_tinyasr_text.txt`,
`spike_whisper_segments.json` (same directory).

## Timing (CPU, this machine)

| | model load | transcribe | realtime factor |
|---|---|---|---|
| TinyASR (`en-es-it-pt`, INT4) | 0.3 s | **18.3 s** | ~41× |
| faster-whisper `small` int8 | 0.8 s | **150.7 s** | ~5× |

TinyASR is **~8.3× faster** on this recording. First-use pack download
(~31 MiB + Silero VAD) succeeded and was cached; later runs offline-ready.

## Transcript density

- TinyASR: 1974 words / 11675 chars, covers 4.3 s → 746.3 s (full duration)
- whisper-small: 2084 words / 11665 chars, 216 segments

Comparable density; no coverage gap on either side.

## Preamble / opening behavior

The recording opens (~4 s in) with low-level overlapping chatter. **Both**
engines transcribe it — no preamble loss on either side (whisper's slice-local
normalization fix holds; TinyASR's chunked full-context pass handles it too).

## Proper nouns (eyeball)

- **Fazioli** (surname): TinyASR ×6, whisper ×1 — TinyASR markedly better.
- **Gaspare** (given name): TinyASR correct ×3; whisper truncates to
  "Gaspar" ×3.
- Shared place/name tokens (Natale, Trapani, Milano, Pagani) match.
- whisper hallucinates "Bzzonnia" ×6; TinyASR produces no such token.
- Opening mumble differs cosmetically ("Aperiscina" vs "a pericina, pizzata");
  TinyASR closer to the intended "apericena".

## Verdict

**Gate passed on this recording:** speed (~8×), proper-noun handling, and
preamble behavior all favor or match TinyASR.

## Caveats

- Single recording; broadcast audio (closer to read speech than to meeting
  audio); no ground-truth WER measured — eyeball comparison only.
- Diarization not exercised (pyannote extra not installed in this venv).
- Multi-speaker quality on real meetings unverified; recommend re-checking on
  a meeting recording before flipping the default.

## Default-switch decision

Per tasks 1.3: TinyASR **may** become the default, in a follow-up change
(explicitly out of scope here). Before flipping, re-validate on a real
multi-speaker meeting recording (caveat above).
