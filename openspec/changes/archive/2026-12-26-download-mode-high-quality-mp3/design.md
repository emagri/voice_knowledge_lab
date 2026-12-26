# Design

## Context

See proposal.md — Why. The resolver (`src/voice_knowledge_lab/media_resolver.py`)
fetches the native audio stream with yt-dlp, decodes with PyAV, resamples to
16 kHz mono (`AudioResampler(format="flt", layout="mono", rate=16000)`), and
encodes via the bundled `libmp3lame` (`add_stream("libmp3lame", rate=16000)`,
`stream.layout = "mono"`, no explicit bitrate). The same
`resolve_media_to_mp3` serves both the pipeline path (URL → `00_audio.mp3`,
used by batch mode and by the stream pipeline's URL resolution) and the CLI
download path (`--mode download`), which moves the temp file to the downloads
directory. The pipeline output feeds ASR, so 16 kHz mono must not change
there.

## Goals / Non-Goals

**Goals:**
- Download mode saves a 44.1 kHz stereo MP3 at 192 kbps (audio-stream-only,
  no system ffmpeg).
- Pipeline resolution output stays byte-for-behavior identical: 16 kHz mono,
  current LAME default bitrate.
- The quality choice is a property of the call site (mode), not a user flag.

**Non-Goals:**
- No CLI flag or config option to select quality.
- No change to batch/stream resolution, frontend launch behavior, or the
  pipeline's `00_audio.mp3` artifact.
- No lossless or source-native passthrough (re-encoding to MP3 is inherent
  to the no-system-ffmpeg constraint).

## Decisions

1. **Parameterize the transcode with an audio-target value, defaulting to
   the current speech target.** Define module-level targets, e.g.
   `SPEECH_TARGET = (16000, "mono", None)` (None bitrate → LAME default,
   preserving today's behavior) and `MUSIC_TARGET = (44100, "stereo", 192000)`.
   `resolve_media_to_mp3(url, destination, target=SPEECH_TARGET)`;
   `_transcode_to_mp3` takes the target and configures
   `AudioResampler(format="flt", layout=..., rate=...)` and
   `stream.bit_rate` accordingly.
   *Alternative considered:* a `--quality` CLI flag — rejected: the user
   wants the change unconditional for download mode, and a flag would add
   spec surface and a mode-dependent CLI contract for no benefit.

2. **Set the bitrate explicitly for the music target; leave the speech
   target on the LAME default.** The spec pins 192 kbps, so the encoder must
   not pick its own; the speech target keeps its current implicit behavior so
   pipeline output is unchanged. *Alternative:* pin a bitrate for both —
   rejected: it would silently change pipeline audio.

3. **Call-site wiring only in `cli.py`'s download branch**
   (`resolve_media_to_mp3(..., target=MUSIC_TARGET)`). The pipeline call
   site in `pipeline.py` keeps the default. This isolates the change by
   construction: no other path can reach the new target accidentally.

4. **Tests probe output properties with PyAV** (sample rate, channel
   layout/count, bitrate) — consistent with the no-system-ffmpeg constraint
   already enforced in the project.

## Risks / Trade-offs

- [Source audio is usually already lossy (Opus/AAC); re-encoding to MP3
  192 kbps stereo is "medium quality", not transparent] → Acceptable and
  stated: the goal is medium-quality retention, not archival.
- [Larger download files (~192 kbps vs. today's ~tens of kbps at 16 kHz
  mono)] → Expected for a retention feature; downloads directory is
  configurable, user controls it.
- [Sources below 44.1 kHz or mono get upsampled/upmixed, adding size without
  fidelity] → Accepted: the spec fixes the output format; the resampler
  handles conversion uniformly.
