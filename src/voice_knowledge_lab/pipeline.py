"""Batch pipeline: STT -> (optional) diarization -> turn formation -> clean -> summarize.

The batch path is turn-grained (change add-speaker-turns-to-batch-pipeline):
transcription returns timed segments, an optional diarization pass produces
speaker spans, segments become turns, and cleaning operates on whole turn
groups. Artifacts of a run directory:

- ``00_audio.mp3``          URL inputs only: the resolved source audio, the
                            first artifact of the run (video-url-ingestion)
- ``00_input.txt``          text URL inputs only: the fetched body triage
                            downloaded (generalized-text-input)
- ``triage.json``           input classification: kind + tags (always written)
- ``01_raw_turns.jsonl``    append-only, one turn per line, as produced
- ``02_cleaned_turns.json`` JSON array, rewritten after each cleaning batch
- ``03_summary.md``         unchanged summary markdown
- ``diarization.json``      raw spans + detected label count (always written;
                            empty when detection is disabled or unavailable)
- ``run_summary.json``      run output incl. label->name mapping and detection
                            status

Text runs (change generalized-text-input) skip resolution/STT/diarization:
triage classifies the input, ``text_ingest`` parses it into turns, and the
shared cleaning/summarization tail runs unchanged.

Artifacts are written incrementally: a failure in a later step never destroys
the results of earlier steps (batch-pipeline spec).

Diarization failure degrades, it does not abort: when detection is enabled but
cannot run, the run completes with the constant speaker label and records
``detection_status: "unavailable"`` in the attribution.

The streaming pipeline is untouched; it shares only ``llm_client`` and
``schemas`` modules with this path.
"""

import json
import shutil
import time
from datetime import datetime
from pathlib import Path

import yaml

from . import text_ingest
from .cleaner import TranscriptCleaner
from .diarizer import (
    DEFAULT_DIARIZATION_MODEL,
    DiarizationUnavailableError,
    run_diarization,
)
from .llm_client import LlamaServerClient
from .media_resolver import is_url, resolve_media_to_mp3
from .schemas import PipelineRunOutput, PipelineStepError, Turn
from .speakers import build_attribution, load_roster
from .stt import DEFAULT_SLICE_SECONDS, build_stt_engine
from .summarizer import TextSummarizer
from .triage import TriageResult, triage
from .turns import (
    CONSTANT_SPEAKER_LABEL,
    DEFAULT_GAP_TOLERANCE_SECONDS,
    DEFAULT_MAX_TURN_DURATION_SECONDS,
    DEFAULT_MIN_SPLIT_SPAN_SECONDS,
    iter_turns,
    split_segments,
)

DEFAULT_TIMEOUT_SECONDS = 600.0
DEFAULT_MAX_TOKENS_CAP = 4096
DEFAULT_MAX_CHUNK_TOKENS = 2000
DEFAULT_CONTEXT_WINDOW_SENTENCES = 3


def load_config(config_path: str | Path = "config/pipeline.yaml") -> dict:
    with Path(config_path).open("r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def _build_client(llm_cfg: dict, step_cfg: dict) -> LlamaServerClient:
    return LlamaServerClient(
        base_url=step_cfg.get("base_url") or llm_cfg["default_base_url"],
        api_key=step_cfg.get("api_key") or llm_cfg.get("default_api_key", "local-llama-cpp"),
        timeout_seconds=step_cfg.get("timeout_seconds")
        or llm_cfg.get("timeout_seconds", DEFAULT_TIMEOUT_SECONDS),
        max_tokens_cap=llm_cfg.get("max_tokens_cap", DEFAULT_MAX_TOKENS_CAP),
        enable_thinking=bool(step_cfg.get("enable_thinking", False)),
    )


def _build_text_turns(
    cfg: dict, triage_result: TriageResult, run_dir: Path
) -> tuple[list[Turn], object, dict[str, str | float | int | None]]:
    """Parse a text input into raw turns and write ``01_raw_turns.jsonl``.

    Tier dispatch follows the triage format tag: structured ``srt``/``vtt``
    parse deterministically, ``html`` is extracted to readable text and then
    goes through the LLM prose tier, ``prose`` goes straight to it. Only the
    LLM tier degrades (inside ``parse_prose``); malformed structured input or
    failed extraction raises for the caller to wrap.
    """
    fmt = next(
        (
            tag.split(":", 1)[1]
            for tag in triage_result.tags
            if tag.startswith("format:")
        ),
        "prose",
    )
    body = Path(triage_result.text_path).read_text(encoding="utf-8")
    meta: dict[str, str | float | int | None] = {"format": fmt}
    if fmt == "srt":
        turns = text_ingest.parse_srt(body)
    elif fmt == "vtt":
        turns = text_ingest.parse_vtt(body)
    else:
        if fmt == "html":
            body = text_ingest.extract_html(body)
        llm_cfg = cfg["llm"]
        steps_cfg = llm_cfg["steps"]
        prose_cfg = steps_cfg.get("text_prose") or steps_cfg["cleaner"]
        chunking_cfg = llm_cfg.get("chunking") or {}
        turns, prose_meta = text_ingest.parse_prose(
            _build_client(llm_cfg, prose_cfg),
            prose_cfg["model"],
            body,
            max_chunk_tokens=chunking_cfg.get(
                "max_chunk_tokens", DEFAULT_MAX_CHUNK_TOKENS
            ),
        )
        meta.update(prose_meta)

    # No voice detection ran for text input: the attribution record reports
    # detection as disabled (labels come from parsing, not from voices).
    attribution = build_attribution("disabled", None, None)
    with (run_dir / "01_raw_turns.jsonl").open("w", encoding="utf-8") as f:
        for turn in turns:
            f.write(turn.model_dump_json() + "\n")
    return turns, attribution, meta


class _ProgressWriter:
    """Writes ``progress.json`` (atomic temp+rename) on step transitions.

    Each step is ``{"name", "state", "seconds"}`` with state one of
    ``pending``/``running``/``done``/``failed``/``skipped``; ``seconds`` is
    set once a step finishes (change add-frontend-launch-status-ux).
    """

    def __init__(self, run_dir: Path):
        self._path = run_dir / "progress.json"
        self._steps: list[dict[str, str | float | None]] = []

    def seed(self, names: list[str]) -> None:
        self._steps = [
            {"name": name, "state": "pending", "seconds": None} for name in names
        ]
        self._write()

    def _set(self, name: str, state: str, seconds: float | None = None) -> None:
        for step in self._steps:
            if step["name"] == name:
                step["state"] = state
                if seconds is not None:
                    step["seconds"] = round(seconds, 2)
        self._write()

    def start(self, name: str) -> None:
        self._set(name, "running")

    def done(self, name: str, seconds: float) -> None:
        self._set(name, "done", seconds)

    def failed(self, name: str) -> None:
        self._set(name, "failed")

    def skip(self, name: str) -> None:
        self._set(name, "skipped")

    def _write(self) -> None:
        tmp = self._path.with_name(self._path.name + ".tmp")
        tmp.write_text(
            json.dumps({"steps": self._steps}, indent=2) + "\n", encoding="utf-8"
        )
        tmp.replace(self._path)


def _new_run_dir(runs_root: Path) -> Path:
    """Create a fresh timestamped run directory (suffix on same-second collision).

    The name carries the ingestion mode (``_batch``, change
    rationalize-modes-and-target-language); the collision suffix keeps the
    mode suffix intact.
    """
    base = datetime.now().strftime("%Y%m%d_%H%M%S") + "_batch"
    run_dir = runs_root / base
    suffix = 1
    while run_dir.exists():
        run_dir = runs_root / f"{base}_{suffix}"
        suffix += 1
    run_dir.mkdir(parents=True, exist_ok=False)
    return run_dir


def run_first_three_steps(
    audio_path: str | Path,
    config_path: str | Path = "config/pipeline.yaml",
    language: str | None = None,
    roster_path: str | Path | None = None,
    target_language: str | None = None,
    stt_engine: str | None = None,
    diarization: str | None = None,
) -> tuple[PipelineRunOutput, Path]:
    cfg = load_config(config_path)
    if stt_engine is not None:
        # CLI --stt-engine overrides the config default (batch mode only;
        # mode validation rejects it for stream/download).
        cfg = {**cfg, "stt": {**cfg.get("stt", {}), "engine": stt_engine}}

    runs_root = Path(cfg.get("output", {}).get("runs_dir", "data/runs"))
    run_dir = _new_run_dir(runs_root)
    progress = _ProgressWriter(run_dir)
    progress.seed(["triage"])

    # --- Triage: classify the input as text or media before any heavy step
    # (generalized-text-input). Tags are printed at run start and persisted.
    progress.start("triage")
    triage_start = time.perf_counter()
    try:
        triage_result = triage(audio_path, run_dir)
    except Exception as exc:  # noqa: BLE001 - re-raised with run context
        progress.failed("triage")
        raise PipelineStepError("triage", run_dir=run_dir, cause=exc) from exc
    (run_dir / "triage.json").write_text(
        json.dumps({"kind": triage_result.kind, "tags": triage_result.tags}, indent=2)
        + "\n",
        encoding="utf-8",
    )
    print("[triage] " + " ".join(triage_result.tags))

    # --- Step 0: produce the run's source audio. URL inputs resolve to
    # 00_audio.mp3 (video-url-ingestion); local media inputs are copied
    # verbatim to 00_audio<suffix> (change add-frontend-launch-status-ux),
    # so every media run has a playable artifact in the run directory.
    input_kind = "url" if is_url(audio_path) else "file"
    source_url = str(audio_path) if input_kind == "url" else None
    if triage_result.kind == "text":
        progress.seed(["triage", "text_ingest", "clean", "summarize"])
    elif input_kind == "url":
        progress.seed(["triage", "resolve", "stt", "diarization", "clean", "summarize"])
    else:
        progress.seed(["triage", "copy", "stt", "diarization", "clean", "summarize"])
    progress.done("triage", time.perf_counter() - triage_start)

    steps_meta: dict[str, dict[str, str | float | int | None]] = {}
    timings: dict[str, float] = {}
    stt_engine_name: str | None = None
    stt_language: str | None = None

    if triage_result.kind == "text":
        # --- Text run: turns come from the parsed text (no resolution,
        # STT, or diarization); cleaning and summarization are shared below.
        progress.start("text_ingest")
        try:
            raw_turns, attribution, text_meta = _build_text_turns(
                cfg, triage_result, run_dir
            )
        except PipelineStepError:
            raise
        except Exception as exc:  # noqa: BLE001 - re-raised with run context
            progress.failed("text_ingest")
            raise PipelineStepError("text_ingest", run_dir=run_dir, cause=exc) from exc
        progress.done("text_ingest", text_meta.get("elapsed_seconds", 0.0))
        steps_meta["text_ingest"] = text_meta
    else:
        if input_kind == "url":
            resolved_audio = run_dir / "00_audio.mp3"
            progress.start("resolve")
            resolve_start = time.perf_counter()
            try:
                resolve_media_to_mp3(source_url, resolved_audio)
            except Exception as exc:  # noqa: BLE001 - re-raised with run context
                progress.failed("resolve")
                raise PipelineStepError("media_resolver", run_dir=run_dir, cause=exc) from exc
            progress.done("resolve", time.perf_counter() - resolve_start)
            audio_path = resolved_audio
        else:
            # Local media input: verbatim copy, original extension preserved
            # (no transcode - the player exists for human review).
            copied_audio = run_dir / f"00_audio{Path(audio_path).suffix}"
            progress.start("copy")
            copy_start = time.perf_counter()
            try:
                shutil.copy2(audio_path, copied_audio)
            except Exception as exc:  # noqa: BLE001 - re-raised with run context
                progress.failed("copy")
                raise PipelineStepError("media_copy", run_dir=run_dir, cause=exc) from exc
            progress.done("copy", time.perf_counter() - copy_start)
            audio_path = copied_audio

        diar_cfg = cfg.get("diarization") or {}
        turns_cfg = cfg.get("turns") or {}
        gap_tolerance = float(
            turns_cfg.get("gap_tolerance_seconds", DEFAULT_GAP_TOLERANCE_SECONDS)
        )
        max_turn_duration = float(
            turns_cfg.get(
                "max_turn_duration_seconds", DEFAULT_MAX_TURN_DURATION_SECONDS
            )
        )

        # --- Step 1: STT (timed segments, no LLM work yet) ---
        stt_cfg = cfg["stt"]
        progress.start("stt")
        try:
            stt = build_stt_engine(stt_cfg)
            stt_engine_name = stt.name
            stt_res = stt.transcribe(audio_path, language=language)
        except PipelineStepError:
            raise
        except Exception as exc:  # noqa: BLE001 - re-raised with run context
            progress.failed("stt")
            raise PipelineStepError("stt", run_dir=run_dir, cause=exc) from exc

        # Language actually used for transcription: the engine-reported
        # language_used, falling back to detected_language (design D2).
        stt_language = (
            stt_res.metadata.get("language_used")
            or stt_res.metadata.get("detected_language")
        )
        timings["stt"] = round(stt_res.elapsed_seconds, 2)
        if not stt_res.segments:
            # Zero segments on a non-empty input: the engine transcribed
            # nothing (e.g. wrong language with a forced-language engine).
            # Fail here with the engine and language named, and record a
            # partial run summary, instead of running the rest of the
            # pipeline on an empty transcript (empty transcription fails
            # the run; change fix-stt-empty-and-summary-language).
            partial = PipelineRunOutput(
                audio_path=str(audio_path),
                input_kind=input_kind,
                source_url=source_url,
                summary=None,
                timings_seconds=timings,
                stt_engine=stt_engine_name,
                stt_language=stt_language,
            )
            (run_dir / "run_summary.json").write_text(
                partial.model_dump_json(indent=2) + "\n", encoding="utf-8"
            )
            progress.failed("stt")
            raise PipelineStepError(
                "stt",
                run_dir=run_dir,
                details={"engine": stt_engine_name, "language": stt_language},
                cause=RuntimeError(
                    f"STT engine '{stt_engine_name}' produced zero transcript "
                    f"segments (language used: {stt_language!r})"
                ),
            )
        progress.done("stt", stt_res.elapsed_seconds)

        # --- Step 2: diarization (optional; failure degrades, never aborts) ---
        spans = None
        detection_status = "disabled"
        failure_reason: str | None = None
        # The --diarization on/off CLI flag overrides the config setting for
        # this run (change add-frontend-launch-status-ux).
        diarization_enabled = {
            "on": True,
            "off": False,
        }.get(diarization, bool(diar_cfg.get("enabled", False)))
        diarization_seconds = 0.0
        if diarization_enabled:
            progress.start("diarization")
            diarization_start = time.perf_counter()
            try:
                spans = run_diarization(
                    audio_path,
                    model_id=diar_cfg.get("model", DEFAULT_DIARIZATION_MODEL),
                    token=diar_cfg.get("token"),
                )
                detection_status = "ok"
            except DiarizationUnavailableError as exc:
                # Degraded diarization is still a completed step.
                spans = None
                detection_status = "unavailable"
                failure_reason = exc.reason
            diarization_seconds = time.perf_counter() - diarization_start
            progress.done("diarization", diarization_seconds)
        else:
            progress.skip("diarization")

        diarization_payload = {
            "enabled": diarization_enabled,
            "model": diar_cfg.get("model", DEFAULT_DIARIZATION_MODEL),
            "detection_status": detection_status,
            "failure_reason": failure_reason,
            "label_count": len({span.label for span in spans}) if spans else 0,
            "spans": [span.model_dump() for span in spans] if spans else [],
        }
        (run_dir / "diarization.json").write_text(
            json.dumps(diarization_payload, indent=2) + "\n", encoding="utf-8"
        )

        # --- Roster and attribution record (a hint, never a constraint) ---
        roster = load_roster(roster_path)
        attribution = build_attribution(
            detection_status, spans, roster, failure_reason=failure_reason
        )

        # --- Step 3: turn formation (append-only raw turns, written as produced) ---
        # With diarization spans, a segment straddling a speaker change is split
        # at word boundaries first (design decision 9).
        segments_for_turns = stt_res.segments
        if spans is not None:
            min_split_span = float(
                turns_cfg.get(
                    "min_split_span_seconds", DEFAULT_MIN_SPLIT_SPAN_SECONDS
                )
            )
            segments_for_turns = split_segments(
                stt_res.segments, spans, min_split_span
            )
        raw_turns_path = run_dir / "01_raw_turns.jsonl"
        raw_turns = []
        with raw_turns_path.open("a", encoding="utf-8") as f:
            for turn in iter_turns(
                segments_for_turns,
                spans=spans,
                gap_tolerance_seconds=gap_tolerance,
                max_turn_duration_seconds=max_turn_duration,
            ):
                # Roster names replace detected labels in the output turns; the
                # raw spans in diarization.json stay the untouched model evidence.
                named = attribution.label_to_name.get(turn.speaker, turn.speaker)
                turn = turn.model_copy(update={"speaker": named})
                f.write(turn.model_dump_json() + "\n")
                f.flush()
                raw_turns.append(turn)
        timings["stt"] = round(stt_res.elapsed_seconds, 2)
        if diarization_enabled:
            timings["diarization"] = round(diarization_seconds, 2)

    llm_cfg = cfg["llm"]
    steps_cfg = llm_cfg["steps"]
    chunking_cfg = llm_cfg.get("chunking") or {}
    max_chunk_tokens = chunking_cfg.get("max_chunk_tokens", DEFAULT_MAX_CHUNK_TOKENS)
    context_window_sentences = chunking_cfg.get(
        "context_window_sentences", DEFAULT_CONTEXT_WINDOW_SENTENCES
    )

    # --- Step 4: cleaning (turn groups; 02 rewritten after each batch) ---
    cleaner_cfg = steps_cfg["cleaner"]
    cleaner = TranscriptCleaner(
        client=_build_client(llm_cfg, cleaner_cfg),
        model=cleaner_cfg["model"],
        temperature=cleaner_cfg.get("temperature", 0.3),
        max_chunk_tokens=max_chunk_tokens,
        context_window_sentences=context_window_sentences,
    )
    cleaned_turns_path = run_dir / "02_cleaned_turns.json"

    def _persist_cleaned(cleaned_so_far: list) -> None:
        cleaned_turns_path.write_text(
            json.dumps([turn.model_dump() for turn in cleaned_so_far], indent=2)
            + "\n",
            encoding="utf-8",
        )

    progress.start("clean")
    try:
        clean_res = cleaner.clean_turns(raw_turns, on_chunk=_persist_cleaned)
    except PipelineStepError:
        raise
    except Exception as exc:  # noqa: BLE001 - re-raised with run context
        progress.failed("clean")
        raise PipelineStepError(
            "cleaner",
            run_dir=run_dir,
            chunk_index=getattr(exc, "chunk_index", None),
            cause=exc,
        ) from exc
    _persist_cleaned(clean_res.turns)
    progress.done("clean", clean_res.elapsed_seconds)

    # --- Step 5: summarization (receives text, as before; the target
    # language steers the summary only, never transcription/cleaning) ---
    sum_cfg = steps_cfg["summarizer"]
    summarizer = TextSummarizer(
        client=_build_client(llm_cfg, sum_cfg),
        model=sum_cfg["model"],
        temperature=sum_cfg.get("temperature", 0.4),
        max_chunk_tokens=max_chunk_tokens,
        target_language=target_language,
    )
    cleaned_text = " ".join(turn.text for turn in clean_res.turns)
    progress.start("summarize")
    try:
        sum_res = summarizer.summarize(cleaned_text)
    except PipelineStepError:
        raise
    except Exception as exc:  # noqa: BLE001 - re-raised with run context
        progress.failed("summarize")
        raise PipelineStepError(
            "summarizer",
            run_dir=run_dir,
            chunk_index=getattr(exc, "chunk_index", None),
            cause=exc,
        ) from exc
    progress.done("summarize", sum_res.elapsed_seconds)
    (run_dir / "03_summary.md").write_text(sum_res.content + "\n", encoding="utf-8")

    timings["cleaner"] = round(clean_res.elapsed_seconds, 2)
    timings["summarizer"] = round(sum_res.elapsed_seconds, 2)

    output = PipelineRunOutput(
        audio_path=str(audio_path),
        input_kind=input_kind,
        source_url=source_url,
        raw_turns=raw_turns,
        cleaned_turns=clean_res.turns,
        summary=sum_res.content,
        timings_seconds=timings,
        speaker_attribution=attribution,
        stt_engine=stt_engine_name,
        stt_language=stt_language,
        steps={**steps_meta, "cleaner": clean_res.metadata},
    )
    (run_dir / "run_summary.json").write_text(
        output.model_dump_json(indent=2) + "\n", encoding="utf-8"
    )
    return output, run_dir