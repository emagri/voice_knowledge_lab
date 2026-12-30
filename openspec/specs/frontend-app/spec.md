# frontend-app Specification

## Purpose

Defines the local web frontend: how it launches pipeline runs through the CLI,
reports their progress, inspects run outputs with synchronized
media/transcript panels, and applies speaker corrections — and the contract
that keeps it decoupled from the CLI backend.

## Requirements

### Requirement: Frontend couples to the CLI only through argv and run artifacts
The frontend SHALL interact with the pipeline exclusively by invoking the CLI
as a subprocess with command-line flags and by reading the run directory
artifacts under `data/runs/`. The frontend MUST NOT import the backend Python
package and MUST NOT write run artifacts directly.

#### Scenario: Launching a run
- **WHEN** the user submits a launch request
- **THEN** the frontend starts `voice-knowledge-lab` with the corresponding
  flags as a subprocess and reads its outputs only from stdout and the run
  directory

#### Scenario: No direct artifact writes
- **WHEN** any frontend feature needs to modify run data
- **THEN** the change is applied by invoking the CLI with the appropriate
  flags, never by writing files in the run directory from the frontend

### Requirement: Guided launch
The frontend SHALL present the ingestion mode as an explicit choice among
three options — process a fixed input (file or URL), process a stream, and
download an audio file from a URL — and SHALL invoke the CLI with the mode
and only the options relevant to that mode. Controls for inapplicable modes
SHALL be hidden and never sent. The language control SHALL be labeled to
make clear it hints the transcriber and does not set the output language;
the target language (EN/IT, default EN) SHALL be offered for fixed-input
mode only. The transcription-engine control (faster-whisper / TinyASR)
SHALL be offered for fixed-input mode only, and SHALL be hidden and never
sent in stream and download modes. Its default selection SHALL be TinyASR
when the TinyASR dependency is importable in the server's environment,
otherwise faster-whisper; when TinyASR is not importable the control SHALL
be disabled and faster-whisper SHALL be the value sent. The diarization
control (On/Off) SHALL be offered for fixed-input mode only, hidden and
never sent otherwise; its default SHALL be On when the diarization
dependencies are importable, otherwise Off, and when Off by default the
control SHALL be disabled with Off sent.

#### Scenario: Batch launch from a file
- **WHEN** the user selects "Process fixed input", provides a local audio
  file, and confirms
- **THEN** the frontend invokes the CLI in fixed-input (batch) mode with the
  transcription language hint, roster (if any), target language, the
  selected transcription engine, and the diarization selection, and the run
  appears in the run list once its directory exists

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

#### Scenario: TinyASR default when installed
- **WHEN** the TinyASR dependency is importable in the server environment
  and the launch form is shown for fixed-input mode
- **THEN** the transcription-engine control shows TinyASR selected

#### Scenario: Engine control locked when TinyASR absent
- **WHEN** the TinyASR dependency is not importable in the server environment
- **THEN** the transcription-engine control is disabled, shows
  faster-whisper, and launches send faster-whisper (or no engine override)

#### Scenario: Diarization default follows availability
- **WHEN** the launch form is shown for fixed-input mode
- **THEN** the diarization control shows On selected when the diarization
  dependencies are importable, and Off with the control disabled otherwise

#### Scenario: Stream launch offers no inapplicable controls
- **WHEN** the user selects "Process stream"
- **THEN** the form hides the input path, roster, target language,
  transcription-engine, and diarization controls, and the frontend invokes
  the CLI in stream mode without them

#### Scenario: Download launch offers no inapplicable controls
- **WHEN** the user selects "Download audio file" and provides a URL
- **THEN** the form hides the transcription language, roster, target
  language, transcription-engine, and diarization controls, and the frontend
  invokes the CLI in download mode with the URL

#### Scenario: Hidden target language is not sent
- **WHEN** the user switches the mode combo away from "Process fixed input"
  after choosing a target language
- **THEN** the target language control is hidden and its value is not sent
  to the CLI

### Requirement: Progress reporting during a run
While a launched run is active, the frontend SHALL display status messages
derived from the CLI's stdout and run-directory signals, SHALL show the
parameters the user set and the exact CLI command being run, and SHALL show
the triage decision as soon as the run directory records it. The frontend
SHALL render the pipeline's step-progress artifact as a per-step view: each
step with its current state, completed steps with their elapsed time, and
the total elapsed time when the run completes or fails. The frontend SHALL
indicate when the run completes or fails.

#### Scenario: Watching an in-progress run
- **WHEN** a run is in progress
- **THEN** the frontend shows status messages sourced from the subprocess
  output without requiring the user to open a terminal

#### Scenario: Parameters and command shown
- **WHEN** a run is launched
- **THEN** the status view shows the parameters in effect and the CLI
  command line the frontend invoked

#### Scenario: Triage decision shown mid-run
- **WHEN** the run's triage record appears in the run directory
- **THEN** the status view shows the triage decision (input kind and tags)

#### Scenario: Step progress with durations
- **WHEN** the run's progress artifact reports step states
- **THEN** the status view lists every step with its state, shows elapsed
  time for completed steps, and shows the total elapsed time when the run
  ends

#### Scenario: Run completion
- **WHEN** the run's `run_summary.json` appears and the subprocess exits
- **THEN** the frontend marks the run as complete and offers its outputs for
  inspection

#### Scenario: Run failure
- **WHEN** the subprocess exits with a non-zero status
- **THEN** the frontend reports the failure with the subprocess's error output

### Requirement: Run inspection with synchronized panels
For an existing run, the frontend SHALL render a media panel (an audio player
playing the run's source-audio artifact — the resolved MP3 for URL runs, the
copied input for local media runs) stacked above a full-width transcript
panel listing turns with speaker and timestamps, synchronized in both
directions: clicking a transcript turn seeks the media to its start time,
and as media playback advances the corresponding turn is highlighted. For
runs whose input was text, the frontend SHALL render the transcript without
the media panel and without timestamps, and SHALL show the run's triage tags.
When the launching session knows the original source URL, the frontend SHALL
offer a link to it.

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

#### Scenario: Local-file run plays its copied audio
- **WHEN** the user inspects a run launched from a local media file
- **THEN** the audio player plays the run directory's copied `00_audio.*`
  artifact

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

### Requirement: Post-hoc speaker correction
The frontend SHALL allow merging detected speakers into a canonical name for a
completed run by invoking the CLI's `--correct-run --merge` flags, and SHALL
reflect the corrected turns on reload.

#### Scenario: Merging two speakers
- **WHEN** the user selects two speakers in a run's transcript and applies a
  merge
- **THEN** the frontend invokes the CLI with `--correct-run` and the
  corresponding `--merge` pair, and the transcript reloads with the canonical
  speaker label

### Requirement: Post-hoc text editing and change inspection
The frontend SHALL allow the user to edit the text of one or more turns of a
completed run by invoking the CLI's `--correct-run --edit-turn` flags, SHALL
display the manual-cleaned view when present (cleaned list otherwise), and
SHALL offer a per-turn control opening a popup showing what the clean step
and the manual-clean step each changed in that turn's text, computed from the
run artifacts.

#### Scenario: Editing a turn's text
- **WHEN** the user edits a turn's text in a completed run and confirms
- **THEN** the frontend invokes the CLI with `--correct-run` and the
corresponding `--edit-turn` pair, and the transcript reloads showing the
edited text

#### Scenario: Manual-cleaned view preferred when present
- **WHEN** the user inspects a run that has `03_manual_cleaned_turns.json`
- **THEN** the transcript panel renders the manual-cleaned view

#### Scenario: Change popup for a turn
- **WHEN** the user opens the change popup for a turn
- **THEN** the popup shows the clean step's changes to that turn's text
  (raw vs cleaned) and the manual-clean step's changes (cleaned vs
  manual-cleaned), each edit distinctly marked

#### Scenario: Popup with no manual edits
- **WHEN** the user opens the change popup for a turn of a run with no
  recorded text edits
- **THEN** the popup shows the clean step's changes and reports that the
  manual-clean step changed nothing

### Requirement: Localhost-only, single-user scope
The frontend SHALL serve only on localhost, require no authentication, and
support one active run at a time.

#### Scenario: Server binding
- **WHEN** the frontend server starts
- **THEN** it binds to a loopback address only and is not reachable from
  other machines
