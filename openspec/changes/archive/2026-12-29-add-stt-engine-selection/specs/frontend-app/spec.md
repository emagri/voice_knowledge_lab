# frontend-app Spec Delta

## MODIFIED Requirements

### Requirement: Guided launch
The frontend SHALL present the ingestion mode as an explicit choice among
three options — process a fixed input (file or URL), process a stream, and
download an audio file from a URL — and SHALL invoke the CLI with the mode and
only the options relevant to that mode. Controls for inapplicable modes SHALL
be hidden and never sent. The language control SHALL be labeled to make clear
it hints the transcriber and does not set the output language; the target
language (EN/IT, default EN) SHALL be offered for fixed-input mode only. The
transcription-engine control (faster-whisper / TinyASR) SHALL be offered for
fixed-input mode only, with faster-whisper as the default selection, and SHALL
be hidden and never sent in stream and download modes.

#### Scenario: Batch launch from a file
- **WHEN** the user selects "Process fixed input", provides a local audio
  file, and confirms
- **THEN** the frontend invokes the CLI in fixed-input (batch) mode with the
  transcription language hint, roster (if any), target language, and the
  selected transcription engine, and the run appears in the run list once its
  directory exists

#### Scenario: URL launch
- **WHEN** the user provides a media URL in fixed-input mode
- **THEN** the frontend invokes the CLI with the URL as input

#### Scenario: Text launch
- **WHEN** the user provides a local text file or a text URL in fixed-input
  mode
- **THEN** the frontend invokes the CLI with that input and the run proceeds
  through text ingestion

#### Scenario: Engine selection sent for batch launches
- **WHEN** the user selects TinyASR in fixed-input mode and confirms
- **THEN** the frontend sends the engine selection to the CLI for that run

#### Scenario: Stream launch offers no inapplicable controls
- **WHEN** the user selects "Process stream"
- **THEN** the form hides the input path, roster, target language, and
  transcription-engine control, and the frontend invokes the CLI in stream
  mode without them

#### Scenario: Download launch offers no inapplicable controls
- **WHEN** the user selects "Download audio file"
- **THEN** the form hides the transcription language, roster, target language,
  and transcription-engine control, and the frontend invokes the CLI in
  download mode with the URL

#### Scenario: Hidden target language is not sent
- **WHEN** the user switches the mode combo away from "Process fixed input"
  after choosing a target language
- **THEN** the target language control is hidden and its value is not sent
  to the CLI
