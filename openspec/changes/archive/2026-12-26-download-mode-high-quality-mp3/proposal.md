# Proposal

## Why

Download mode (`--mode download`) exists to save the audio of a remote media
URL locally for retention — and the `input-triage` spec explicitly steers
music inputs to it. But the resolver currently produces a 16 kHz mono MP3
everywhere, a speech/ASR-oriented format: it discards everything above 8 kHz
and collapses the stereo image, which is unsuitable even for medium-quality
music retention. Pipeline resolution (batch/stream) should stay 16 kHz mono
because it feeds transcription, but download mode should preserve full-band
stereo audio.

## What Changes

- Download mode (`--mode download`) now produces a **44.1 kHz stereo MP3 at
  192 kbps** instead of 16 kHz mono, for medium-quality retention of music
  and other full-band content.
- The media resolver's transcode step becomes parameterized by an audio
  target (sample rate, channel layout, bitrate); the pipeline resolution
  path keeps the existing 16 kHz mono target unchanged.
- No CLI flag is added: the quality change is unconditional for download
  mode only. Batch and stream URL resolution, and all other outputs, are
  unaffected.

## Capabilities

### New Capabilities

(none)

### Modified Capabilities

- `remote-media-ingestion`: the "Audio extraction without system ffmpeg"
  requirement changes — URL resolution yields a 16 kHz mono MP3 for the
  pipeline, while download mode yields a 44.1 kHz stereo MP3 at 192 kbps.
  Both remain audio-stream-only extractions produced without system ffmpeg.

## Impact

- `src/voice_knowledge_lab/media_resolver.py`: `_transcode_to_mp3` gains an
  audio-target parameter (sample rate, layout, bitrate); `resolve_media_to_mp3`
  accepts/selects the target.
- `src/voice_knowledge_lab/cli.py`: the download-mode call site requests the
  44.1 kHz stereo 192 kbps target; the pipeline call site keeps 16 kHz mono.
- Tests: `tests/test_media_resolver.py` (assert output properties per mode);
  any smoke tests covering download mode.
- No new dependencies: libmp3lame (bundled via PyAV) already supports
  MPEG-1 Layer III at 44.1 kHz stereo / 192 kbps.
