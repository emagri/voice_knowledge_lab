# Proposal

## Why

The batch pipeline's intended use is producing a report about a meeting with several
participants, but it currently flattens every recording into a single undifferentiated
string. Timestamps are discarded inside `stt.py` the moment whisper's segments are joined,
and no speaker information exists anywhere in the data model. The result is one turn for
the whole meeting: a report that cannot say who said what, or when.

## What Changes

- **Turn-grained batch artifacts.** The batch pipeline emits a list of turns —
  `{index, start_seconds, end_seconds, speaker, text}` — instead of one text blob.
  `01_raw_transcript.txt` becomes `01_raw_turns.jsonl`, and
  `02_cleaned_text.txt` becomes `02_cleaned_turns.json`. **BREAKING**: the artifact names
  and formats change; `02_cleaned_text.txt` is removed with no compatibility shim.
- **Batch-only.** The streaming pipeline keeps its current chunk-based output untouched.
- **Speaker diarization as a separate, optional pass.** A new dependency
  (`pyannote.audio`, with `torch`) runs alongside the existing transcription rather than
  replacing it, so `stt.py`'s slice-local normalization logic is unchanged. Controlled by
  `diarization.enabled`.
- **Turns always, labels optionally.** Output is pause-segmented into multiple turns even
  when diarization is off; the `speaker` field is then a constant `SPEAKER_0`.
- **Word-level splitting at speaker changes.** A transcription segment that spans a
  detected speaker change is split at word boundaries (whisper word timestamps) into
  multiple turns, with a minimum-duration guard against diarizer flicker. Added after the
  first real run showed 78% of turns straddling speaker changes (see the design's
  decision 9).
- **Optional participant roster.** A caller-supplied JSON may name speakers; names are
  matched to detected clusters by order of first appearance in the audio. The roster is a
  hint, never a constraint — a mismatch with the detected cluster count does not fail the
  run.
- **Speaker relabeling as a second pass.** After a run, a user can state that two detected
  labels are the same person; the corrected report is derived without any model inference
  and without re-running the pipeline.
- **Diarizer failure degrades, it does not abort.** If diarization is enabled but cannot
  run, the run still produces a full report with a constant speaker label.

### Out of scope

- Conceptual map and hypertext/wiki output (the `concept_map.py` / `hypertext.py` stubs
  and their `schemas.py` models stay untouched).
- Speaker diarization in the streaming pipeline.
- Separating overlapping speech. If two people talk at once, the pipeline may assign the
  span to a single speaker.
- Resolving speaker names by voice, voice enrollment, or a cross-run speaker registry.

## Capabilities

### New Capabilities
- `speaker-turns`: who spoke when — segmentation of a recording into speaker turns,
  assignment of speaker labels from voice (or a constant when disabled), optional naming
  from a participant roster, and post-hoc correction of assigned labels without re-running
  inference.

### Modified Capabilities
- `batch-pipeline`: the artifacts a batch run produces become turn-grained, cleaning
  operates on turn groups rather than free text while preserving turn identity, and a
  diarization failure degrades to a single label instead of failing the run.

## Impact

**Code**
- `stt.py`: return whisper segments with their offsets (and word timings) instead of
  joining to a string.
- New `diarizer.py` (pyannote pass), `turns.py` (segment/span intersection and merging),
  `speaker_overrides.py` (second-pass relabeling).
- `cleaner.py` and `transcript_chunker.py`: chunk and clean turn groups, returning turns.
- `pipeline.py`: new steps, new artifact writers, degradation path.
- `schemas.py`: turn and roster models; `StepResult.content: str` and
  `PipelineRunOutput.cleaned_text: str` no longer describe cleaning output.
- `cli.py`: a relabel subcommand; the roster input parameter.
- `config/pipeline.yaml`: a `diarization:` section.

**Dependencies**: `pyannote.audio` (pulls `torch`, `torchaudio`, `lightning`) added to
`pyproject.toml`. Optional at import time so the fast path runs without them.

**Setup prerequisite**: pyannote weights are gated on Hugging Face. An account, acceptance
of the conditions on three model repositories, and an `HF_TOKEN` are required for
`diarization.enabled: true`. This is a one-time human step outside the codebase.

**Tests**: existing batch tests assert on text artifacts and will need to move to the turn
format. New tests cover turn formation, roster mapping, overrides, and the degradation
path. Tests continue to use stdlib `unittest` with STT, LLM, and diarizer fakes.