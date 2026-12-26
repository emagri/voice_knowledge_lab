# Remote Media Ingestion Specification

## Purpose

Lets the batch pipeline take a remote media URL (video, e.g. YouTube, or a
streamed audio URL) as input, resolving it to a local MP3 audio file before
transcription — or, in download-only mode, saving just that MP3 locally — so
videos do not need manual download and conversion first.

## Requirements

### Requirement: Remote media URL accepted as batch input
The batch CLI SHALL accept an `http(s)` URL as the input argument, in addition
to a local file path. A local file path SHALL behave exactly as before. Before
any resolution runs, the URL SHALL be triaged: a URL denoting remote media
SHALL be resolved to a local audio file before any pipeline step runs; a URL
not denoting remote media SHALL be handled as text input (see text-ingestion).

#### Scenario: URL input is resolved before the pipeline
- **WHEN** the batch CLI is invoked with an `http(s)` URL that denotes remote media
- **THEN** the system resolves the URL to a local MP3 audio file and runs the pipeline on that file

#### Scenario: Local file input is unchanged
- **WHEN** the batch CLI is invoked with a local audio file path
- **THEN** the pipeline runs on that file with no resolution step and no audio conversion

#### Scenario: Non-media URL is routed to text ingestion
- **WHEN** the batch CLI is invoked with an `http(s)` URL that does not denote remote media
- **THEN** the system fetches the URL as text and runs the text ingestion path instead of media resolution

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

### Requirement: Resolution failure is reported, not silent
If a URL cannot be resolved (unsupported site, network failure, no audio
stream available), the system SHALL report the failure with the offending URL
and exit non-zero, leaving any already-written run artifacts on disk.

#### Scenario: Unsupported or unreachable URL
- **WHEN** a URL input cannot be resolved to audio
- **THEN** the system reports which URL failed and why, exits non-zero, and preserves the run directory containing any earlier artifacts

### Requirement: Download-only mode saves a local MP3 without running the pipeline
The CLI SHALL support the `download` ingestion mode (`--mode download`) that
resolves a URL input to a local MP3 and stops: no run directory, no pipeline
step. The MP3 goes to a configurable downloads directory named after the
media title by default; `--output PATH` overrides the destination. The mode
applies to URL inputs only; a local file path SHALL be rejected with a clear
error. The former `--download-only` flag is removed (**BREAKING**): migrate
by using `--mode download`.

#### Scenario: Download-only saves the MP3 and stops
- **WHEN** the CLI is invoked with a URL and `--mode download`
- **THEN** a local MP3 of the media audio is saved and no transcription, cleaning, or summarization runs and no run directory is created

#### Scenario: Output path override
- **WHEN** `--mode download` is combined with `--output PATH`
- **THEN** the MP3 is saved at that path

#### Scenario: Download-only with a local file is rejected
- **WHEN** `--mode download` is combined with a local file path input
- **THEN** the CLI reports the invalid combination and exits non-zero
  without resolving or converting anything

#### Scenario: Batch mode with a URL runs the pipeline
- **WHEN** the CLI is invoked with a media URL in the default (batch) mode
- **THEN** the URL is resolved to audio and the batch pipeline runs on it,
  exactly as before

### Requirement: Resolved audio is the pipeline input
The rest of the batch pipeline (transcription, diarization, turn building,
cleaning, summarization) SHALL run on the resolved MP3 file with no
URL-specific behavior.

#### Scenario: Downstream stages consume the resolved file
- **WHEN** a URL input has been resolved to a local MP3
- **THEN** all subsequent steps read the resolved MP3 and produce the same artifacts they would for an equivalent local file
