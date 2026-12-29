# Voice Knowledge Lab

Pipeline for transcribing, cleaning, and summarizing audio — and for parsing
already-written text — with local models.

Three ingestion modes, selected explicitly with `--mode`:

- **Batch** (`--mode batch`, the default): run the full STT → Clean → Summarize pipeline on a recorded file or a media URL (e.g. YouTube), or parse a text file / web page / subtitle file straight into speaker turns and clean + summarize them.
- **Streaming** (`--mode stream`): ingest a live audio stream (or real-time file replay), producing a raw transcript in near-real time while transcription-free cleaning catches up afterwards.
- **Download** (`--mode download`): resolve a URL to a local MP3 and stop — no run directory, no pipeline. The escape hatch when a media URL is music, not speech.

Each mode requires exactly the input it uses and rejects options that do not
apply to it (no silent ignoring): batch takes a file/text/URL input; stream
takes none (the source comes from the configuration); download takes a URL.

Every batch input is **triaged** first: the program detects whether it is text
or media and prints tags such as `[triage] input:text format:srt` or
`[triage] input:media source:url`. The tags are persisted as `triage.json` in
the run directory. Media inputs are always assumed to contain speech; for a
music URL, use `--mode download` to save the MP3 and stop.

## Prerequisites

- [uv](https://docs.astral.sh/uv/) and the local virtualenv (`.venv`).
- A local LLM server (llama.cpp / Ollama) serving a chat model, per `config/pipeline.yaml`
  (default `http://localhost:9091/v1`). Required for the cleaning and summarization stages.
- The faster-whisper model referenced by `stt.model_size` in the config
  (default `"small"`, CPU/int8; a local model directory path is also accepted).
- Batch transcription engine: `faster-whisper` (default) or `tinyasr`
  (optional extra — see [Transcription engines](#transcription-engines-batch)).
- No system `ffmpeg` needed — audio decoding goes through the `av` Python package.
- Input audio is **not** included in this repository (`data/` is git-ignored).
  Create `data/samples/` and drop your own recordings there, then point the CLI
  at them as in the examples below.

## Speaker diarization: setup prerequisites (Hugging Face gate)

Speaker detection is **enabled by default** in `config/pipeline.yaml` and runs
the pyannote diarization pipeline, whose weights are hosted on Hugging Face.
The steps below are therefore the required path for diarized output; without
them runs still complete, degrading to the constant speaker label (see below).
A fresh machine needs these one-time steps:

1. **Install the optional extra** (pulls `pyannote.audio`, `torch`, ~1–2 GB):

   ```bash
   uv sync --extra diarization
   ```

   The extra is optional: without it the diarizer degrades gracefully
   (`detection_status: "unavailable"`) and the run completes with the constant
   speaker label.

   **Warning — re-syncs remove the extra.** `uv sync` is an exact sync: a later
   bare `uv sync` (or `uv sync` with any other extra set) silently uninstalls
   `pyannote.audio` and `torch`, and the next diarized run degrades with
   `No module named 'torch'`. Run diarized batches with
   `uv run --extra diarization ...` — `--extra` on `uv run` guarantees the
   packages at run time, and plain `uv run` never strips them.

2. **Accept the model conditions** on Hugging Face, with your account:

   - `pyannote/speaker-diarization-community-1` — the default pipeline used
     here. Visit https://hf.co/pyannote/speaker-diarization-community-1 and
     accept the user conditions (the access form asks for company/university
     and website; `individual` / personal non-commercial use is fine).
   - If you prefer the original gated pipeline instead
     (`pyannote/speaker-diarization-3.1`), accept the conditions on **all
     three** repos: `pyannote/speaker-diarization-3.1`,
     `pyannote/segmentation-3.0` and `pyannote/embedding`, and set
     `diarization.model: pyannote/speaker-diarization-3.1` in the config.

3. **Log in to Hugging Face** (needed for gated repos; community-1 downloads
   anonymously once its conditions are accepted, but a token is the safe
   default):

   ```bash
   hf auth login        # or: export HF_TOKEN=hf_...
   ```

   The token is read automatically from `~/.cache/huggingface/token` or the
   `HF_TOKEN` environment variable; no code change is needed.

After these steps a diarized batch run works out of the box:

```bash
uv run --extra diarization voice-knowledge-lab data/samples/Patrimoniale.mp3
```

(The `turns.max_turn_duration_seconds` key in `config/pipeline.yaml` bounds
turn length so continuous audio never collapses into one oversized turn.)

If the gate blocks the download anyway (conditions not accepted, no token,
network error), the run **degrades, it does not fail**: it completes with a
single constant speaker label (`SPEAKER_0`) and records
`speaker_attribution.detection_status: "unavailable"` in `run_summary.json`.

Measured cost on a 16-core CPU box (see the change's `diarization-spike.md`):
~2.9 GB peak memory and roughly 0.7–2x real time depending on recording
length — minutes for a typical meeting, tolerable for batch use.

## Transcription engines (batch)

Batch mode supports two transcription engines, selectable per run with
`--stt-engine` (config default: `stt.engine`; default `faster-whisper`):

- **faster-whisper** (default): the model in `stt.model_size`, with automatic
  language detection per slice.
- **TinyASR** (optional extra): `uv sync --extra tinyasr`, then run with
  `uv run --extra tinyasr ...` — as with the diarization extra, a later bare
  `uv sync` removes it (exact sync); `--extra` on `uv run` keeps it at run
  time. Recognizes exactly one language per run (`--language`, or
  `stt.tinyasr.language`, default `it`); the default language pack
  `en-es-it-pt` (en/es/it/pt) downloads once on first use (~31 MiB,
  checksum-verified cache) — no Hugging Face acceptance needed. A language
  outside the pack selects the pack containing it. Air-gapped runs:
  `stt.tinyasr.local_model_dir` (a directory with `<pack>.tzf.gz` +
  `silero_vad.onnx`) and `stt.tinyasr.offline: true`.

`--stt-engine` applies to batch mode only (stream and download reject it;
streaming transcription stays on faster-whisper). The engine used is recorded
as `stt_engine` in `run_summary.json`. The frontend offers the choice in the
fixed-input (batch) launch form only.

## Run

```bash
# Batch mode: STT → Clean → Summarize on a file
uv run voice-knowledge-lab data/samples/Patrimoniale.mp3 --config config/pipeline.yaml

# Batch mode on a remote media URL: the audio is fetched and converted to a
# 16 kHz mono MP3 first (00_audio.mp3), then the pipeline runs as usual
uv run voice-knowledge-lab "https://www.youtube.com/watch?v=..." --config config/pipeline.yaml

# Text input: a subtitle file, a plain-text file, or any web page. Triage
# classifies it (e.g. [triage] input:text format:srt); structured .srt/.vtt
# files parse deterministically, pages and prose go through the LLM tier
uv run voice-knowledge-lab data/samples/interview.srt --config config/pipeline.yaml
uv run voice-knowledge-lab "https://example.com/article" --config config/pipeline.yaml

# Download mode: save just the MP3 (data/downloads/<title>.mp3), no pipeline
uv run voice-knowledge-lab "https://www.youtube.com/watch?v=..." --mode download

# Streaming mode: live ingestion with real-time file replay as the source
uv run voice-knowledge-lab --mode stream --config config/pipeline.yaml

# Batch mode with an Italian summary (transcription/cleaning stay in the
# original language)
uv run voice-knowledge-lab data/samples/interview.srt --target-language it
```

URL inputs are resolved by yt-dlp, which fetches the platform's native audio
stream, and PyAV re-encodes it to a 16 kHz mono MP3 via the bundled
`libmp3lame` encoder — **no system `ffmpeg` needed** (design decision 2). The
resolved `00_audio.mp3` is the first artifact of the run and the input for
every later step; local-file runs are untouched. If a platform changes and a
URL stops resolving, upgrade yt-dlp: `uv lock --upgrade-package yt-dlp && uv sync`.

Options:

| Option | Description | Modes |
|---|---|---|
| `audio` | Input file — audio (`.wav`, `.mp3`, `.m4a`, …) or text (`.txt`, `.srt`, `.vtt`, `.md`) — or an `http(s)` URL (media or text); required for batch, URL-only for download, rejected for stream | batch, download |
| `--config` | Path to YAML config (default `config/pipeline.yaml`) | all |
| `--mode` | Ingestion mode: `batch` (default), `stream`, or `download` | all |
| `--language` | Optional language code hint for the transcriber (e.g. `en`, `it`) | batch, stream |
| `--roster` | Optional JSON roster naming the participants (see below) | batch |
| `--target-language` | Language of the summary (`en`, `it`; default `en`); transcription and cleaning stay in the input's original language | batch |
| `--output PATH` | Destination MP3 path for `--mode download` (default: `output.downloads_dir` from the config, `data/downloads`, filename derived from the media title) | download |
| `--correct-run` | Apply post-hoc corrections (speaker merges and/or text edits) to an existing run directory (no model calls) | — |
| `--merge OLD=CANONICAL` | A speaker correction for `--correct-run`; repeatable | — |
| `--edit-turn N=TEXT` | A manual text correction for `--correct-run`: replace the text of turn `N` (see below); repeatable | — |

Inapplicable options are rejected with a clear error (exit code 2), never
silently ignored. `--correct-run`/`--merge` operate on an existing run
directory, outside the mode system.

The streaming source is configured in `config/pipeline.yaml` under `source.type`
(`file_replay` for testing, `network_stream` for live audio).

## Output

Each run writes to a timestamped directory under `data/runs/` whose name
carries the ingestion mode: `<timestamp>_batch` for batch runs and
`<timestamp>_stream` for stream runs. The mode is also recorded in the run
summary (`mode` key in `run_summary.json` / `stream_summary.json`). Download
mode creates no run directory.

- Batch (turn-grained):

  | File | Format | When written |
  |---|---|---|
  | `00_audio.mp3` | 16 kHz mono MP3 of the source audio | URL inputs only, before any pipeline step; local-file runs have no such artifact |
  | `00_input.txt` | fetched body of a text URL | text URL inputs only, during triage |
  | `01_raw_turns.jsonl` | JSONL, one turn per line (`{index, start_seconds, end_seconds, speaker, text}`; timings are `null` for text-derived turns) | append-only, turn by turn as produced |
  | `02_cleaned_turns.json` | JSON array of the same turn objects | rewritten after each cleaning batch |
  | `03_summary.md` | Markdown | when summarization completes |
  | `text_edits.json` | `{turn_index: text}` manual-clean record | only after a text edit is applied (see below) |
  | `03_manual_cleaned_turns.json` | JSON array like `02`, with the edited turns' text swapped in | regenerated by the same edit that updates `text_edits.json` |
  | `diarization.json` | raw speaker spans + detected label count | after the diarization step (empty spans when detection is off/unavailable) |
  | `speaker_overrides.json` | `{old_speaker: canonical_speaker}` | only after a correction is applied (see below) |
  | `run_summary.json` | run output incl. `mode` (`batch`), `speaker_attribution` (label→name mapping, detection status) | at the end |
  | `triage.json` | `{kind, tags}` — the detected input type (e.g. `["input:text", "format:srt"]`) | right after triage, before any pipeline step |

  Artifacts are written **incrementally**: the run directory is created at start and each
  file appears as soon as its step completes, so a failure in a later step never destroys
  earlier work. When a step fails, the CLI prints the failing step (and chunk, when the
  input was chunked) plus the run directory holding any partial artifacts, and exits non-zero.
- Streaming: `raw_transcript.jsonl` (+ `.txt`), `cleaned_transcript.jsonl` (+ `.txt`),
  `lag_metrics.jsonl`, `stream_summary.json` (records `mode: stream`).

## Speaker turns (batch)

The batch pipeline segments the recording into speaker turns even when speaker
detection is disabled (every turn then carries the constant label `SPEAKER_0`);
turn boundaries fall at silences (`turns.gap_tolerance_seconds`, default 2.0).
With `diarization.enabled: true`, an optional pyannote pass labels the voices;
its failure degrades to the constant label and is recorded in `run_summary.json`
(see the setup prerequisites above for the Hugging Face gate).

An optional **participant roster** names speakers:

```bash
uv run voice-knowledge-lab meeting.mp3 --roster roster.json
```

`roster.json` is `{"names": ["Ana", "Bea", "Cy"]}` (or a bare list). Names are
matched to detected labels in order of first appearance; the roster is a hint,
never a constraint — fewer or more names than detected labels never fails the
run, and a roster supplied while detection is disabled is accepted and ignored.
The resolved `label → name` mapping is always recorded in `run_summary.json`.

## Correcting speaker attribution after a run

Detected labels only distinguish voices; they carry no identity guarantee, and
one voice can be split across labels (or two voices merged). Corrections are
stated after the fact and applied **without any model inference** — no STT,
no diarization, no LLM calls:

```bash
# "SPEAKER_01 and SPEAKER_03 are the same person"
uv run voice-knowledge-lab --correct-run data/runs/<run> \
    --merge SPEAKER_01=SPEAKER_03
```

This merges the recorded overrides into `run_dir/speaker_overrides.json` and
rewrites `02_cleaned_turns.json` with the corrected turn list. `01_raw_turns.jsonl`
and `diarization.json` stay untouched as evidence of what the models produced.
The correction is idempotent, and overrides are scoped to that run directory —
they never affect other runs. Repeat `--merge` for several pairs; the override
file accumulates them (keep values canonical; don't chain `A=B, B=C`).

## Correcting turn text after a run (manual clean)

The clean step is an LLM call and can get text wrong (misheard words,
over-edits). Turn text can be restated after the fact, on the same
post-hoc correction surface — no STT, no cleaning, no LLM calls:

```bash
# "Turn 3's text should read ..." (repeatable; pairs with --merge)
uv run voice-knowledge-lab --correct-run data/runs/<run> \
    --edit-turn 3="corrected text for turn three"
```

Each edit is recorded in `run_dir/text_edits.json` (`{turn_index: text}`)
and `03_manual_cleaned_turns.json` is regenerated from the current cleaned
turn list with the edited text swapped in — only `text` differs; speaker
labels (including any speaker merges already applied), timestamps and turn
order are preserved. `01_raw_turns.jsonl` and `02_cleaned_turns.json` stay
untouched as evidence. An edit naming a turn outside the run's turn list, or
with empty text, is rejected with an error and nothing is written. Recording
is idempotent (the file is the union of prior and new edits) and edits are
scoped to a single run directory.

**Manual-clean is a terminal overlay:** applying an edit triggers no
downstream re-processing — the summary and every other artifact stay exactly
as produced, and the edited text is the final artifact of the run.
Re-summarizing from the manual-cleaned text is a future explicit action.

In the frontend, the transcript panel shows the manual-cleaned view when it
exists (cleaned list otherwise), each turn carries an **edit** control for
inline text correction, and a **changes** control opens a popup with the
word-level diffs of the clean step (raw vs cleaned) and the manual-clean
step (cleaned vs manual-cleaned), distinctly marked; for turns without
manual edits it reports that the manual-clean step changed nothing.

## Batch pipeline: long recordings, bounded LLM calls

Transcripts are grouped into **whole turns** within `llm.chunking.max_chunk_tokens`
(default 2000 estimated tokens); a turn is never split and an oversized turn gets its
own group. Each group gets its own LLM call as a numbered list, and the JSON array
that comes back is repaired against the input by index, so turn count, speaker labels
and start times survive cleaning. Consecutive groups carry a bounded window of prior
cleaned sentences (`llm.chunking.context_window_sentences`, default 3) as context only.
The summarizer receives the cleaned text and uses the same chunk budget, falling back to
map-reduce when it exceeds the budget.

LLM calls are bounded and thinking is off by default:

| Config key | Default | Meaning |
|---|---|---|
| `llm.timeout_seconds` | `600.0` | Per-call HTTP timeout (overridable per step via `llm.steps.<step>.timeout_seconds`) |
| `llm.max_tokens_cap` | `4096` | Hard cap on requested generation per call (always an integer) |
| `llm.steps.<step>.enable_thinking` | `false` | Request model thinking/reasoning output off; if the server returns reasoning content anyway, it is excluded from the output and flagged as `reasoning_content_unexpected` in step metadata |
| `llm.chunking.max_chunk_tokens` | `2000` | Transcript chunk size for cleaning/summarizing |
| `llm.chunking.context_window_sentences` | `3` | Prior cleaned sentences carried between chunks |

Thinking stays disabled by default because reasoning tokens are generated before any
visible answer: at local generation speeds (~10 tokens/sec) they would multiply cleaning
latency several-fold with no benefit for punctuation/typo fixing.

## Web frontend

A local web UI (`frontend/`) launches runs, follows their progress, and
inspects outputs with synchronized audio/transcript panels (click a transcript
turn to seek the media; playback highlights the active turn). It couples to
the CLI only through subprocess invocation and the run-directory artifacts —
the CLI remains fully usable on its own.

Setup and run:

```bash
uv sync --extra frontend
uv run --extra frontend python frontend/server.py
# then open http://127.0.0.1:8321
```

Constraints (by design):

- **Localhost only, single user, no auth.** The server binds to 127.0.0.1.
- **One run at a time**: launching while a run is active is rejected (HTTP 409).
- The media panel is always an audio player: the backend persists only audio
  (`00_audio.mp3`) for every run, including URL sources. Runs launched from a
  URL in the same frontend session get an "open source" link; the URL is kept
  client-side only and is not written into the run artifacts.
- Post-hoc management is speaker correction and manual text cleaning only,
  applied through the CLI's `--correct-run` flags (`--merge` and
  `--edit-turn`; see "Correcting speaker attribution after a run" and
  "Correcting turn text after a run (manual clean)"). The transcript panel
  prefers the manual-cleaned view (`03_manual_cleaned_turns.json`) when it
  exists, offers inline per-turn text editing, and a per-turn **changes**
  popup showing the clean-step and manual-clean-step word-level diffs.

**Warning — re-syncs remove the extra.** Like the diarization extra, a later
bare `uv sync` silently uninstalls `fastapi`/`uvicorn`. Start the server with
`uv run --extra frontend ...` (guarantees the packages at run time), and the
frontend unit tests skip themselves when the extra is absent.

## Tests

No pytest — tests are stdlib `unittest`. Run each module:

```bash
PYTHONPATH=src .venv/bin/python -m unittest tests.test_<name>
```

(STT and LLM are faked in unit tests; the real-model paths are covered by the e2e runs.)
