# Spec Delta

## MODIFIED Requirements

### Requirement: Audio extraction without system ffmpeg
For a URL input, the system SHALL extract only the audio stream of the remote
media and produce an MP3 file, without requiring a system ffmpeg installation
or any other external media tool. Pipeline resolution (batch and stream)
SHALL produce a 16 kHz mono MP3. Download mode SHALL produce a 44.1 kHz
stereo MP3 at 192 kbps, preserving full-band audio for retention.

#### Scenario: Video URL yields an audio-only MP3
- **WHEN** a video URL whose media streams are split (separate video and
  audio streams) is resolved for the pipeline
- **THEN** the system produces a single MP3 containing only the audio, at 16 kHz mono

#### Scenario: Download mode preserves stereo quality
- **WHEN** the CLI is invoked with a media URL and `--mode download`
- **THEN** the saved MP3 contains only the audio, at 44.1 kHz stereo and 192 kbps
