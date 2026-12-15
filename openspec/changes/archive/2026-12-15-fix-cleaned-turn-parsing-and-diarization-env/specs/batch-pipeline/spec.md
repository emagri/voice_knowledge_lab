# Spec Delta

## ADDED Requirements

### Requirement: Cleaning degradation preserves raw turn text

When a cleaning response cannot yield a plausible cleaned string for a turn, the cleaned output SHALL keep the raw text of that turn rather than replacing it with the unusable response content. The step metadata SHALL record how many turns were flagged this way, so the degradation is observable in the run summary.

#### Scenario: Unparseable response keeps raw text

- **WHEN** a cleaning response contains neither a parseable array of cleaned strings nor a recoverable numbered structure
- **THEN** every turn of that group keeps its raw text, and the step metadata records the flagged turns

#### Scenario: Numeric-only cleaning result is rejected

- **WHEN** a parsed cleaning result for a turn is only a number (for example a bare index echoed back)
- **THEN** that turn keeps its raw text instead of the numeric value, and the step metadata records the rejection

#### Scenario: Implausibly short cleaning result is rejected

- **WHEN** a parsed cleaning result for a turn whose raw text is long is drastically shorter than the raw text
- **THEN** that turn keeps its raw text, and the step metadata records the rejection

### Requirement: Numbered cleaning responses are recovered

When a cleaning response echoes the turn numbering format instead of returning a parseable array, the pipeline SHALL recover the text following each numbering marker as the cleaned string for that turn, provided the markers match the prompt numbering and appear in ascending order starting at zero. Inconsistent or partial structures SHALL fall back to the degradation behavior (raw text kept).

#### Scenario: Echoed numbered response is salvaged

- **WHEN** a cleaning response consists of the prompt's numbering markers followed by cleaned text, in ascending order from zero
- **THEN** the cleaned output contains the recovered text for each turn, not the raw fallback

#### Scenario: Inconsistent numbering falls back to raw text

- **WHEN** a cleaning response's numbering markers do not match the prompt numbering or are not in ascending order from zero
- **THEN** the affected turns keep their raw text and the step metadata records the flagged turns