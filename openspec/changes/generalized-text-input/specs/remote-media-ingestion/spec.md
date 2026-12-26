# Spec Delta

## MODIFIED Requirements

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
