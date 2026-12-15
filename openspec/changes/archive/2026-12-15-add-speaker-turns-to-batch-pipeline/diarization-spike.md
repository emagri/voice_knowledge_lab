# Diarization spike — task 1.2

Measured numbers from running speaker detection on real recordings on this
CPU box (16 cores, no GPU), as verification for task 1.2.

## Environment

- `pyannote.audio` 4.2.0, `torch` 2.15.0+cu132 (CPU used), Python 3.13
- Model: `pyannote/speaker-diarization-community-1` (the gated
  `speaker-diarization-3.1` pipeline was not measured: its access request was
  still pending at spike time; community-1 is the same pipeline lineage and
  ungated once conditions are accepted)
- Script: `diarization-spike.py` (this directory), audio decoded at 16 kHz
  mono float32 via the same `faster_whisper.audio.decode_audio` path the batch
  STT uses

## Recording A — `data/samples/Il_brumale_Carduccian_Dannunziano.mp3`

Italian podcast, two human voices, 748.9 s (12.5 min) of audio.

| Metric | Value |
|---|---|
| Model load (warm cache) | 5.2 s (cold, including download: 17.2 s on a shorter file) |
| Audio decode | 1.8 s |
| Diarization wall-clock | **1073.0 s (0.70x real time — slower than realtime)** |
| Peak RSS (whole process, incl. torch) | **2933 MB** |
| Detected labels | **4** (`SPEAKER_00`..`SPEAKER_03`) |

### Is a voice split across labels? Yes.

The recording has two speakers, but detection produced four labels:

- `SPEAKER_01` (21 spans), `SPEAKER_02` (70 spans) and `SPEAKER_03` (50 spans)
  interleave throughout the recording — the two voices are split across three
  labels, with long fragments alternating between them.
- `SPEAKER_00` appears only twice, as sub-second fragments (likely noise or
  a cough).
- Many sub-second spans (e.g. 95.39–95.44 s) fragment the timeline further.
- Overlapping spans occur (simultaneous speech, e.g. around 23.9–34.3 s),
  which the design explicitly does not separate.

This is exactly the "one voice split into two labels" risk from the design's
risk section, and it validates the post-hoc overrides workflow (task 9.x) as
a real path rather than a fallback: a user reviewing `01_raw_turns.jsonl`
would state the merges (e.g. `SPEAKER_01/02/03 -> one canonical label`,
`SPEAKER_00 -> drop/absorb`).

## Recording B — `data/samples/Patrimoniale.mp3` (sanity check)

Single speaker, 126.0 s. Diarization: 55.7 s (2.26x real time), 1 label
detected (`SPEAKER_00`), as expected. Peak RSS ~2.9 GB.

## Observations for task 10.1

- Runtime grows superlinearly with audio length: 126 s of audio took 2.26x
  real time, 749 s took 0.70x real time. A 1-hour recording should be
  expected to take on the order of 1.5–2x real time (~1.5–2 h) on this box.
  Task 10.1 should compare against this, not against recording A alone.
- Peak memory is stable at ~2.9 GB regardless of length observed so far.
- The detected-label count is unreliable as a speaker count (4 labels for 2
  voices here); the roster-mapping spec already treats cluster count as a
  hint, never a constraint.

## Follow-up: full pipeline run (task 10.1)

The wired pipeline was run end to end on the same recording
(`data/runs/20261214_233928`, `diarization.enabled: true`):

| Step | Wall-clock |
|---|---|
| STT (faster-whisper small, CPU int8) | 220.8 s |
| Diarization (community-1) | **521.1 s** (1.44x real time) |
| Cleaning (turn groups, Qwen3.5-4B local) | 338.8 s |
| Summarization | 102.1 s |

- Diarization came in at roughly **half the spike's 1073 s**: the spike
  included torch first-call initialization inside the timed region; this run
  had a warm cache and warm allocator. Treat 1073 s as the pessimistic bound
  and ~520 s as the warm-cache figure for a 12.5-minute recording.
- Output: 46 raw turns = 46 cleaned turns, attribution preserved through
  cleaning, `diarization.json` with 143 spans / 4 labels, `run_summary.json`
  with `detection_status: "ok"`.
- The correction workflow was verified on a copy of this run:
  `--correct-run … --merge SPEAKER_01=SPEAKER_02` unified the label sets,
  rewrote `02_cleaned_turns.json`, left `01_raw_turns.jsonl` untouched, and
  was idempotent on the second invocation.