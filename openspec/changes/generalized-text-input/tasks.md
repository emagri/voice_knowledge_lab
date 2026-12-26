# Tasks

## 1. Schema and triage foundation

- [x] 1.1 Make `Turn.start_seconds`/`end_seconds` optional (`float | None`) in `src/voice_knowledge_lab/schemas.py` and update the model docstring; verify with a new unit test in `tests/test_schemas.py` covering JSON round-trip of a turn without timings and that audio-shaped turns still validate
- [x] 1.2 Add `src/voice_knowledge_lab/triage.py`: local sniffing (text extensions, media extensions, magic-byte fallback, clear failure otherwise) and URL probing (yt-dlp metadata without download, then bounded plain-HTTP fetch with content sniff); verify with `tests/test_triage.py` covering file kinds, unknown-extension failure, and media-vs-text URL probing with yt-dlp/fetch stubbed
- [x] 1.3 Wire triage into `run_first_three_steps` before step 0: persist `triage.json` in the run directory and print the tags at CLI start; verify with a pipeline test that `triage.json` exists with expected tags for a text input and an audio input, and that the CLI prints them (extend `tests/test_media_cli.py` or add `tests/test_triage_cli.py`)

## 2. Text ingestion

- [x] 2.1 Add deterministic `.srt` and `.vtt` parsers in `src/voice_knowledge_lab/text_ingest.py` producing labeled turns (unlabeled content falls back to the constant label); verify with `tests/test_text_ingest.py` covering both formats, label extraction, and the constant-label fallback
- [x] 2.2 Add the HTML readable-text extraction tier using `trafilatura` (add the dependency to `pyproject.toml`); verify with a unit test in `tests/test_text_ingest.py` using a saved HTML fixture that navigation/markup noise is stripped
- [x] 2.3 Add the LLM prose tier via the existing `llm_client`: JSON turn output, monologue → constant label, best-effort fallback to a single constant label on failure/unparseable output with the degradation recorded in run steps metadata; verify with mocked-LLM tests in `tests/test_text_ingest.py` for dialogue, monologue, and failure-degradation paths
- [x] 2.4 Route text runs through `run_first_three_steps` at the turn-formation boundary (skip resolution/STT/diarization; cleaning and summarization unchanged); verify with an end-to-end pipeline test on a local `.srt` fixture that raw turns, cleaned turns, summary, and `triage.json` are all produced

## 3. Defaults and documentation

- [x] 3.1 Flip `diarization.enabled` to `true` in `config/pipeline.yaml` and verify a diarization-less environment still completes a run with `detection_status: unavailable` (existing degradation test in `tests/test_pipeline_diarization.py` plus a config-load assertion)
- [x] 3.2 Update `README.md`: text input usage (file and URL), triage tags, and that the diarization setup (extra install + HF conditions) is now the required path for diarized output; verify the documented CLI examples run as written

## 4. Frontend

- [x] 4.1 Extend the launch flow in `frontend/server.py` and the UI to accept text inputs (local text file or text URL) and pass them to the CLI; verify with `tests/test_frontend_api.py` that a text launch invokes the CLI with the right argv
- [x] 4.2 Render text runs without the media panel and without timestamps, keeping audio-run behavior unchanged; verify with a frontend API test serving a text run's turns (null timings) and a manual check of the transcript view
- [x] 4.3 Display the run's triage tags (read `triage.json`) in the run list/inspection view for both text and audio runs; verify with a frontend API test and a manual check

## 5. Integration verification

- [x] 5.1 Run the full test suite (`uv run pytest`) and confirm an audio batch run, `--download-only`, and `--stream` behave exactly as before the change; record the result in the change review

### Verification notes (2026-12-26)

- Full suite: 260 passed, 0 failed (`uv run --with pytest pytest tests/`).
- Live audio batch (`data/samples/_Patrimoniale.mp3`): completed end-to-end
  (STT 26.5s, cleaner 49.4s, summarizer 18.7s). Diarization degraded as
  designed in this venv (no torch): `detection_status: "unavailable"`,
  constant label, run not aborted — confirms task 3.1 on a real run.
- Live `--download-only` on a YouTube URL: MP3 saved, no pipeline run.
- `--stream`: launches cleanly (verified with a temp config; note the shipped
  `source.path` points at `Patrimoniale.mp3` while the file on disk is
  `_Patrimoniale.mp3` — a pre-existing mismatch, untouched by this change).
- Live text batch (`sample.srt`): completed end-to-end with real LLM server.
