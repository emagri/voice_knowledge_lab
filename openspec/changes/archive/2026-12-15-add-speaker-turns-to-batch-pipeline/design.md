# Design

## Context

See `proposal.md` — Why. The constraints that shape the approach:

- `stt.py` deliberately transcribes long files in slices with VAD-snapped boundaries,
  because whole-file normalization silently dropped quiet passages. That logic is
  load-bearing and stays as it is.
- `StepResult.content` and `PipelineRunOutput.cleaned_text` are `str`. Every step and the
  CLI currently treat output as one string.
- The batch `batch-pipeline` spec already requires incremental artifact writes and bounded
  LLM calls; both requirements survive this change, with turn-grain added.
- The machine is CPU-only (16 cores, no GPU), and local LLM generation runs at roughly
  10 tokens/sec. Call count and model load time both matter.
- The streaming pipeline shares `models.py` but not the batch code path. It is untouched.

## Goals / Non-Goals

**Goals:**
- Turn-grained artifacts as the single batch output format, for one speaker and many.
- Diarization as an optional pass that cannot damage the existing transcription path.
- Speaker attribution correctable after a run without inference.
- Degrade to a usable report whenever attribution fails, rather than producing nothing.

**Non-Goals:**
- No change to `stt.py` slicing, chunking, or VAD behavior.
- No cross-run speaker registry, voice enrollment, or name-by-voice resolution.
- No overlap separation, no streaming diarization.
- No changes to `concept_map.py`, `hypertext.py`, or their `schemas.py` models.

## Decisions

### 1. A separate diarizer pass, intersected with whisper segments

Diarization runs as its own pass over the decoded audio and produces time spans with
labels. Whisper segments are then attributed by majority overlap:

```
  audio
    +-----------------------------+----------------------------+
    |                             |                            |
    v                             v                            |
  faster-whisper (unchanged)     diarizer (new, optional)     |
    segments [(s,e,text)]         spans [(s,e,label)]          |
    |                             |                            |
    +-------------+---------------+                            |
                  v                                            |
        attribute each segment by                              |
        majority overlap                                       |
                  |                                            |
                  v                                            |
        merge consecutive same-label segments                  |
        (gap tolerance from config) --> TURNS                  |
```

**Alternative considered: WhisperX.** Rejected. It replaces `stt.py` and pins its own
faster-whisper and wav2vec2 versions, putting the hard-won slice-normalization fix and its
diagnosis at risk, and it makes diarizer quality impossible to measure in isolation.
Intersecting two independent outputs keeps the transcription path byte-identical.

**Consequence:** a segment straddling a speaker change gets one label unless it is split —
measured on real meeting audio the straddle is *not* rare (see decision 9), so word-level
splitting was added.

### 9. Speaker changes inside a segment split at word boundaries (added after the 10.1 run)

The first full pipeline run on `Il_brumale_Carduccian_Dannunziano.mp3` showed **36 of 46
turns (78%) straddling more than one diarizer label**: whisper's VAD emits 10–60 s segments,
and majority-overlap labeling flattens a segment that covers several exchanges to its
dominant speaker. The original "merging keeps this rare" assumption was wrong, and the
overrides remedy cannot fix it (overrides merge labels; they cannot split a turn).

Fix: transcribe with `word_timestamps=True` and split each segment into sub-segments at
word boundaries where the diarizer's label changes, so a multi-speaker segment becomes
multiple turns. Two guards:

- **Minimum span duration** (`turns.min_split_span_seconds`, default 0.75 s): a label group
  shorter than the threshold is merged into its larger neighbour, so diarizer flicker
  (sub-second spurious spans — the spike showed many) does not shatter turns.
- **Word boundaries only**: a split never lands mid-word; segment text is partitioned at
  whitespace, so no word is cut.

The load-bearing slicing, VAD and normalization logic in `stt.py` is untouched (decision 1's
rejection of WhisperX stands); word timestamps are an additive decoder option, and segments
without word timings pass through splitting unchanged.

**Alternative considered:** splitting by proportional character allocation. Rejected — the
same "invents alignment" objection as in decision 5; word timings are real evidence,
proportions are not.

**Consequence:** `SttSegment` carries word timings (memory-only; they are not persisted in
the turn artifacts). Diarizer label quality still bounds turn quality: a mis-split voice
still needs the overrides pass, and a diarizer that misses a change still produces one
merged turn.

Label selection uses majority overlap, and on equal overlap the **more specific (shorter)
span wins**: pyannote emits nested refinement hypotheses (a long span containing a short
span of another label — observed in the 10.1 run's spans), and a first-seen tie-break let
the outer hypothesis swallow the inner one, flattening exactly the speaker changes the
split exists to catch.

### 2. Turns are always produced; the speaker field is the only variable

Segmentation happens at silences whether or not detection runs. With detection off, every
turn gets the same label. **Alternative considered:** one giant turn when detection is off.
Rejected — it makes the output format depend on configuration, forcing every consumer to
branch, and it is barely better than today's blob.

### 3. Roster mapping is applied, never validated

The roster maps labels to names by order of first appearance. The count of names is never
compared against the count of detected labels, and a mismatch produces no error: a wrong
cluster count is equally possible with no roster at all, so enforcing agreement would be
enforcing nothing. A roster supplied while detection is disabled is accepted and ignored,
because no voice analysis was performed to attribute names.

The resolved `label -> name` mapping is written into `run_summary.json`. This is the
diagnostic that makes a wrong mapping traceable after the fact, and it is the reason a
mismatch does not need to fail the run.

### 4. Corrections live in an overrides file, not in the generated JSON

Post-hoc corrections are recorded in `run_dir/speaker_overrides.json` as
`{detected_label: canonical_label}`. The cleaned turn list is regenerated from raw turns
plus overrides.

**Alternative considered:** let the user edit `02_cleaned_turns.json` directly. Rejected:
the pipeline rewrites that file after every cleaning batch, so a hand edit would be
destroyed by any re-run, and provenance would be lost — nothing would distinguish corrected
text from generated text.

**Consequences:** `01_raw_turns.jsonl` and `diarization.json` stay untouched as evidence of
what the models produced; the corrected list is always derivable; applying a correction is
idempotent. Overrides are scoped to a run directory, since a detected label in one run has
no relationship to the same label in another.

### 5. Cleaning operates on turn groups

The cleaner sends N whole turns per call as a numbered list and asks for a JSON array back
with matching indices, so turn boundaries survive the LLM. Chunking stays token-budgeted,
reusing the `len(text) // 3` estimate; a turn larger than the budget becomes its own group
and is never split. Speaker label and start time are carried by the pipeline, not by the
model: the prompt never asks the model to preserve them, and a mismatched or short array is
repaired against the input by index rather than trusted.

**Alternative considered:** one call per turn. Rejected on latency — a one-hour meeting is
100-200 turns, and at ~10 tokens/sec that is hours. **Alternative considered:** clean the
blob and reallocate cleaned sentences back onto turns by length. Rejected as fragile: it
invents alignment where the structure is already known.

### 6. Artifact set

```
  run_dir/
    01_raw_turns.jsonl        append-only, one turn per line, as produced
    02_cleaned_turns.json     JSON array, rewritten after each cleaning batch
    03_summary.md             unchanged
    diarization.json          raw spans + detected label count
    speaker_overrides.json    present only after a correction
    run_summary.json          + label->name mapping, detection status
```

`01` is JSONL because it is written incrementally during the run and can be large; `02` is
a JSON array because that is the deliverable and a meeting's turns are small enough that
rewriting the file per batch is cheap. **Alternative considered:** JSONL for both.
Rejected — the consumer asked for a list, and `02` is short enough to rewrite safely.

### 7. Diarizer failure degrades

If detection is enabled but cannot run — missing token, weights not cached, model error —
the run completes with one constant label and records the failure in `run_summary.json`.
The alternative, aborting, would discard a complete transcription to lose a label that the
user can assign by hand anyway.

### 8. Dependency placement

`pyannote.audio` and `torch` are optional extras, imported lazily inside the diarizer, so
`diarization.enabled: false` and the whole test suite run without them installed.
**Alternative considered:** a hard dependency. Rejected because it would make every test
run and every single-speaker run pay for a model this project does not need most of the
time.

## Risks / Trade-offs

- **One voice split into two labels** (or two voices merged) → the most common diarization
  failure. The overrides path is the remedy, and it is a real workflow rather than a
  fallback: the user reviews `01_raw_turns.jsonl` and states the merges. Unmeasured until
  the spike in task 1.2 runs on real meeting audio.
- **Order-based name mapping shifts every name after a mis-split** → mitigated by
  recording the mapping in `run_summary.json`, so a wrong report is diagnosable, not
  silent. Not preventable: the roster carries no voice information.
- **Diarization runtime on CPU is unknown** → measured in task 1.2 before any spec-level
  timing claim. Batch use makes minutes tolerable, but the number must be known.
- **Install weight**: `torch` adds roughly 1-2 GB to a project that currently has five
  small dependencies → contained by decision 8, which keeps it optional.
- **HF gate is a setup step outside the code** → documented in the README as a prerequisite
  for `diarization.enabled: true`, with the failure mode (task 7) making its absence
  non-fatal.
- **Breaking artifact change**: existing scripts or habits keyed to `02_cleaned_text.txt`
  break. No compatibility shim, per the proposal; the run directory is self-describing.

## Migration Plan

1. Land turn formation and artifacts with detection disabled, so the format change is
   verifiable without the heavy dependency.
2. Land the diarizer behind `diarization.enabled`, default off until the runtime spike
   gives a real number.
3. Land the overrides tool, which needs only a completed run to test against.
4. Update `README.md` artifact table and document the HF gate.

Rollback is per-step: each stage is behind configuration or additive, except the artifact
rename, which is the one-way door. Reverting it means reverting the change.

## Open Questions

- Default value of the turn gap tolerance, and whether it should scale with the chunker's
  `pause_threshold_seconds`. Needs real audio to answer; does not affect the specs.
- Whether `03_summary.md` should reference speaker names. Out of scope here; the summarizer
  keeps receiving text as it does today.