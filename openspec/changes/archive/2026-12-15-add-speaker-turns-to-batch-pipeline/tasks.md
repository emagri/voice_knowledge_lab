# Tasks

## 1. Dependency and diarization spike

- [x] 1.1 Add `pyannote.audio` as an optional extra in `pyproject.toml` and verify
      `uv sync --extra diarization` installs it while the default `uv sync` still leaves the
      existing test suite passing without torch present
- [x] 1.2 Spike: run speaker detection on one real multi-speaker recording on this CPU box
      and record wall-clock time, peak memory, detected label count, and whether a voice is
      split across labels. Verification: a short notes file in the change directory with the
      measured numbers, as done for `stt-preamble-loss-diagnosis.md` in the previous change
- [x] 1.3 Document the Hugging Face gate as a setup prerequisite (account, accept the
      conditions on the pipeline, segmentation and embedding repos, `HF_TOKEN`).
      Verification: README section written such that a fresh machine reaches a working
      `diarization.enabled: true` run by following it

## 2. Turn and roster data models

- [x] 2.1 Add turn, roster and speaker-attribution models to `schemas.py`, and retire
      `StepResult.content: str` / `PipelineRunOutput.cleaned_text: str` from the batch path.
      Verification: `tests/test_schemas.py` covers JSON round-trip of a turn list and rejects
      a turn missing start time or speaker
- [x] 2.2 Verify the streaming pipeline still imports and passes `tests/test_streaming_pipeline.py`
      after the `models.py` / `schemas.py` changes, since both paths share those modules

## 3. Transcription returns segments instead of a blob

- [x] 3.1 Change `stt.py` to return whisper segments with absolute offsets (slice offset
      applied) rather than joining to a string. Verification: a unit test with a fake model
      spanning two slices asserts every returned segment carries an absolute start and end,
      and that `_slice_boundaries` behavior is unchanged
- [x] 3.2 Verify `tests/test_pipeline_smoke.py` still exercises the STT path end to end with
      the fake model after the return type changes

## 4. Turn formation

- [x] 4.1 Implement segmentation and merging in a new `turns.py`: group segments into turns
      at silences with a configurable gap tolerance, never splitting a segment.
      Verification: `tests/test_turns.py` covers a single-speaker recording producing several
      turns, consecutive same-speaker segments merging, and a silence longer than the
      tolerance forcing a new turn
- [x] 4.2 Implement label assignment by majority overlap between segments and speaker spans,
      including the case where a segment straddles two spans. Verification: unit test with a
      fake span list asserting the majority label wins and a half-and-half segment is assigned
      without error
- [x] 4.3 Verify the constant-label path: with detection disabled, every turn carries the
      same label and the output is structurally identical to a multi-speaker one
      (asserted as a schema equality in `tests/test_turns.py`)

## 5. Diarizer pass

- [x] 5.1 Implement the optional diarizer wrapper with a lazy import, so
      `diarization.enabled: false` never touches torch. Verification: a unit test asserting
      the module imports and the batch path runs with torch unavailable
- [x] 5.2 Implement the degradation path: when detection is enabled but fails, fall back to
      a constant label and record unavailability in the run summary. Verification:
      `tests/test_diarizer.py` simulates a missing token and asserts the run still completes
      with a full turn list and the failure recorded
- [x] 5.3 Write `diarization.json` with the raw spans and detected label count.
      Verification: unit test asserts the file exists after a run and contains the spans the
      fake diarizer produced

## 6. Roster and attribution record

- [x] 6.1 Implement roster loading and order-of-first-appearance label-to-name mapping.
      Verification: `tests/test_speakers.py` covers a matching roster, a roster with fewer
      names than labels, and a roster with more names than labels — the latter two complete
      normally with no error
- [x] 6.2 Verify a roster supplied while detection is disabled is accepted and ignored,
      producing a full turn list with the constant label
- [x] 6.3 Write the resolved label-to-name mapping and detection status into
      `run_summary.json`. Verification: unit test asserts the mapping is present and matches
      first-appearance order in the audio

## 7. Turn-aware cleaning

- [x] 7.1 Extend `transcript_chunker.py` to group whole turns within the token budget, never
      splitting a turn and giving an oversized turn its own group. Verification:
      `tests/test_transcript_chunking.py` covers turn grouping, an over-budget turn, and a
      single-sentence turn
- [x] 7.2 Change the cleaner to send numbered turn groups and parse a JSON array back,
      repairing a short or mis-ordered response against the input by index. Verification:
      `tests/test_cleaner_turns.py` (or the existing cleaner test extended) covers the happy
      path, a truncated array, and a non-JSON response
- [x] 7.3 Verify cleaning preserves attribution: every cleaned turn keeps the raw turn's
      speaker and start time, and the cleaned list has the same turn count as the input
- [x] 7.4 Verify a mid-run cleaning failure leaves the turns cleaned so far on disk and
      reports the failing chunk, per the existing partial-work requirement

## 8. Pipeline wiring and artifacts

- [x] 8.1 Rewire `pipeline.py` to the turn flow and write the new artifact set:
      `01_raw_turns.jsonl` (append-only), `02_cleaned_turns.json` (rewritten per batch),
      `diarization.json`, `run_summary.json`. Remove `01_raw_transcript.txt` and
      `02_cleaned_text.txt`. Verification: an integration test with fakes asserts the run
      directory contents and that `01` is appended incrementally rather than written once
- [x] 8.2 Verify incremental persistence still holds: when summarization fails after cleaning,
      the run directory keeps raw turns and cleaned turns
- [x] 8.3 Update the `README.md` artifact table and the run output description for the new
      filenames and formats. Verification: the documented commands and file list match what a
      real run produces

## 9. Speaker correction second pass

- [x] 9.1 Implement overrides loading and corrected-list regeneration from raw turns plus
      `speaker_overrides.json`, with no model calls. Verification: `tests/test_speaker_overrides.py`
      asserts a merged label unifies both sets of turns and that no STT, diarizer or LLM fake
      was invoked
- [x] 9.2 Add the CLI entry point for applying corrections to an existing run directory.
      Verification: running the command against a completed run rewrites
      `02_cleaned_turns.json` and writes `speaker_overrides.json`, and is idempotent when run
      twice
- [x] 9.3 Verify corrections are scoped to one run: a second run over a different recording
      is unaffected by an existing run's overrides
- [x] 9.4 Document the correction workflow in `README.md`. Verification: the documented
      sequence reproduces a corrected report on a completed run

## 10. Integration check

- [x] 10.1 Run the full batch pipeline on a real multi-speaker recording with
      `diarization.enabled: true` and confirm the run produces a plausible turn list, a
      correct artifact set, and a runtime consistent with the task 1.2 measurement.
      Verification: the run directory is inspected and the timings compared against the spike
- [x] 10.2 Run the full test suite with the default dependency set (no torch) and confirm
      every test passes, per the project's stdlib `unittest` convention

## 11. Word-level splitting at speaker changes (added after the 10.1 run)

- [x] 11.1 Add `WordTiming` to `schemas.py` and `words` to `SttSegment`; transcribe with
      `word_timestamps=True` in `stt.py`. Verification: a unit test asserts word timings
      survive on returned segments and that segments without words (fakes) still work
- [x] 11.2 Implement `split_segments` in `turns.py`: split a word-timed segment at label
      changes, merging label groups shorter than `min_split_span_seconds` (default 0.75)
      into their larger neighbour; never split mid-word. Verification: `tests/test_turns.py`
      covers a two-speaker segment splitting into two turns, a flicker span not splitting,
      and word-less segments passing through unchanged
- [x] 11.3 Wire the split into `pipeline.py` (applied when spans exist) with
      `turns.min_split_span_seconds` in the config. Verification: an integration test with
      fakes asserts a straddling segment produces turns on both sides of the change
- [x] 11.4 Re-run the batch pipeline on `Il_brumale_Carduccian_Dannunziano.mp3` with
      `diarization.enabled: true` and compare turn count and straddle rate against
      run `20261214_233928`. Verification: a short notes file in the change directory
      with the comparison numbers

## Workflow follow-up

- Archive the change after the project's review requirements are satisfied.
- Verify the archived result: `openspec/specs/speaker-turns/spec.md` exists and the
  `batch-pipeline` spec reflects the deltas.