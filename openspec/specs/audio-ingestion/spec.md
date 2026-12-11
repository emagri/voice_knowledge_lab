# Audio Ingestion Specification

## Purpose

Captures live audio from a pluggable source and delivers a continuous stream of audio frames to the downstream pipeline stages.

## Requirements

### Requirement: Pluggable audio sources
The system SHALL support multiple audio source types behind a common interface, selectable through configuration, so that additional sources can be added without changing downstream stages.

#### Scenario: Selecting a source by configuration
- **WHEN** the pipeline is started with a configured source type
- **THEN** the system activates the matching audio source adapter and begins delivering frames

### Requirement: Network stream ingestion
The system SHALL ingest audio from a network stream and decode it into a continuous stream of PCM frames at a fixed sample rate.

#### Scenario: Decoding a live network stream
- **WHEN** a valid network stream is configured as the source
- **THEN** the system decodes it and emits PCM frames continuously at the configured sample rate

### Requirement: File replay source
The system SHALL support replaying a recorded audio file as a source, emitting frames at real-time pace, for development and testing without a live stream.

#### Scenario: Replaying a file for testing
- **WHEN** a recorded audio file is configured as the source
- **THEN** the system emits its frames at real-time pace through the same interface as a live source

### Requirement: Source failure reporting
The system SHALL detect and report source failures such as disconnection or decoding errors instead of silently stopping.

#### Scenario: Stream disconnects mid-run
- **WHEN** the audio source disconnects or fails to decode
- **THEN** the system surfaces an error describing the failure and stops frame delivery
