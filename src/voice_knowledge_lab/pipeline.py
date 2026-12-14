# src/voice_lab/pipeline.py
from datetime import datetime
from pathlib import Path

import yaml

from .cleaner import TranscriptCleaner
from .llm_client import LlamaServerClient
from .schemas import PipelineRunOutput, PipelineStepError
from .stt import DEFAULT_SLICE_SECONDS, SpeechToTextEngine
from .summarizer import TextSummarizer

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


def _new_run_dir(runs_root: Path) -> Path:
    """Create a fresh timestamped run directory (suffix on same-second collision)."""
    base = datetime.now().strftime("%Y%m%d_%H%M%S")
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
) -> tuple[PipelineRunOutput, Path]:
    cfg = load_config(config_path)

    runs_root = Path(cfg.get("output", {}).get("runs_dir", "data/runs"))
    run_dir = _new_run_dir(runs_root)

    # --- Step 1: STT (artifact written immediately, before any LLM work) ---
    stt_cfg = cfg["stt"]
    try:
        stt = SpeechToTextEngine(
            model_size=stt_cfg["model_size"],
            device=stt_cfg["device"],
            compute_type=stt_cfg["compute_type"],
            slice_seconds=stt_cfg.get("slice_seconds", DEFAULT_SLICE_SECONDS),
        )
        stt_res = stt.transcribe(audio_path, language=language)
    except PipelineStepError:
        raise
    except Exception as exc:  # noqa: BLE001 - re-raised with run context
        raise PipelineStepError("stt", run_dir=run_dir, cause=exc) from exc
    (run_dir / "01_raw_transcript.txt").write_text(stt_res.content + "\n", encoding="utf-8")

    llm_cfg = cfg["llm"]
    steps_cfg = llm_cfg["steps"]
    chunking_cfg = llm_cfg.get("chunking") or {}
    max_chunk_tokens = chunking_cfg.get("max_chunk_tokens", DEFAULT_MAX_CHUNK_TOKENS)
    context_window_sentences = chunking_cfg.get(
        "context_window_sentences", DEFAULT_CONTEXT_WINDOW_SENTENCES
    )

    # --- Step 2: cleaning (chunked for long transcripts) ---
    cleaner_cfg = steps_cfg["cleaner"]
    cleaner = TranscriptCleaner(
        client=_build_client(llm_cfg, cleaner_cfg),
        model=cleaner_cfg["model"],
        temperature=cleaner_cfg.get("temperature", 0.3),
        max_chunk_tokens=max_chunk_tokens,
        context_window_sentences=context_window_sentences,
    )
    try:
        clean_res = cleaner.clean(stt_res.content)
    except PipelineStepError:
        raise
    except Exception as exc:  # noqa: BLE001 - re-raised with run context
        raise PipelineStepError(
            "cleaner",
            run_dir=run_dir,
            chunk_index=getattr(exc, "chunk_index", None),
            cause=exc,
        ) from exc
    (run_dir / "02_cleaned_text.txt").write_text(clean_res.content + "\n", encoding="utf-8")

    # --- Step 3: summarization ---
    sum_cfg = steps_cfg["summarizer"]
    summarizer = TextSummarizer(
        client=_build_client(llm_cfg, sum_cfg),
        model=sum_cfg["model"],
        temperature=sum_cfg.get("temperature", 0.4),
        max_chunk_tokens=max_chunk_tokens,
    )
    try:
        sum_res = summarizer.summarize(clean_res.content)
    except PipelineStepError:
        raise
    except Exception as exc:  # noqa: BLE001 - re-raised with run context
        raise PipelineStepError(
            "summarizer",
            run_dir=run_dir,
            chunk_index=getattr(exc, "chunk_index", None),
            cause=exc,
        ) from exc
    (run_dir / "03_summary.md").write_text(sum_res.content + "\n", encoding="utf-8")

    output = PipelineRunOutput(
        audio_path=str(audio_path),
        raw_transcript=stt_res.content,
        cleaned_text=clean_res.content,
        summary=sum_res.content,
        timings_seconds={
            "stt": round(stt_res.elapsed_seconds, 2),
            "cleaner": round(clean_res.elapsed_seconds, 2),
            "summarizer": round(sum_res.elapsed_seconds, 2),
        },
    )
    (run_dir / "run_summary.json").write_text(output.model_dump_json(indent=2) + "\n", encoding="utf-8")
    return output, run_dir
