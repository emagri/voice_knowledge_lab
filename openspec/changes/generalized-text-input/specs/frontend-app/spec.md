# Spec Delta

## MODIFIED Requirements

### Requirement: Guided launch
The frontend SHALL present the launch options supported by the CLI (input file
or URL — audio, video, or text; language, roster, config, batch/stream mode)
and invoke the CLI with the user's choices.

#### Scenario: Batch launch from a file
- **WHEN** the user selects a local audio file and confirms
- **THEN** the frontend invokes the CLI with that file path and the selected
  options, and the run appears in the run list once its directory exists

#### Scenario: URL launch
- **WHEN** the user provides a media URL
- **THEN** the frontend invokes the CLI with the URL as input

#### Scenario: Text launch
- **WHEN** the user provides a local text file or a text URL
- **THEN** the frontend invokes the CLI with that input and the run proceeds
  through text ingestion

### Requirement: Run inspection with synchronized panels
For an existing run, the frontend SHALL render a media panel (an audio player;
the backend persists only audio for every run) stacked above a full-width
transcript panel listing turns with speaker and timestamps, synchronized in
both directions: clicking a transcript turn seeks the media to its start time,
and as media playback advances the corresponding turn is highlighted. For runs
whose input was text, the frontend SHALL render the transcript without the
media panel and without timestamps, and SHALL show the run's triage tags. When
the launching session knows the original source URL, the frontend SHALL offer
a link to it.

#### Scenario: Jump from transcript to media
- **WHEN** the user clicks a transcript turn
- **THEN** the media panel seeks to that turn's `start_seconds` and plays from
  there

#### Scenario: Highlight follows playback
- **WHEN** media playback reaches a turn's time range
- **THEN** the transcript panel highlights that turn and scrolls it into view,
  unless the user is scrolling the transcript manually, in which case
  auto-scrolling pauses and resumes on a turn click or after a short idle
  period

#### Scenario: Source link for URL-launched runs
- **WHEN** the user launched the run from a media URL in the same frontend
  session and inspects that run
- **THEN** the frontend shows a link to the original source URL

#### Scenario: Text run inspection
- **WHEN** the user inspects a run whose input was text
- **THEN** the frontend shows the turn list without a media panel or
  timestamps, and displays the run's triage tags

#### Scenario: Triage tags shown for audio runs
- **WHEN** the user inspects any run
- **THEN** the frontend displays the triage tags recorded for that run
