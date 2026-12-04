# src/voice_lab/pipeline.py
from datetime import datetime
from pathlib import Path
import yaml

from .cleaner import TranscriptCleaner
from .llm_client import LlamaServerClient
from .schemas import PipelineRunOutput
from .stt import SpeechToTextEngine
from .summarizer import TextSummarizer


def load_config(config_path: str | Path = "config/pipeline.yaml") -> dict:
    with Path(config_path).open("r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def _build_client(llm_cfg: dict, step_cfg: dict) -> LlamaServerClient:
    return LlamaServerClient(
        base_url=step_cfg.get("base_url") or llm_cfg["default_base_url"],
        api_key=step_cfg.get("api_key") or llm_cfg.get("default_api_key", "local-llama-cpp"),
        timeout_seconds=llm_cfg.get("timeout_seconds", 120.0),
    )


def run_first_three_steps(
    audio_path: str | Path,
    config_path: str | Path = "config/pipeline.yaml",
    language: str | None = None,
) -> tuple[PipelineRunOutput, Path]:
    cfg = load_config(config_path)

    stt_cfg = cfg["stt"]
    stt = SpeechToTextEngine(
        model_size=stt_cfg["model_size"],
        device=stt_cfg["device"],
        compute_type=stt_cfg["compute_type"],
    )
    stt_res = stt.transcribe(audio_path, language=language)

    llm_cfg = cfg["llm"]
    steps_cfg = llm_cfg["steps"]

    cleaner_cfg = steps_cfg["cleaner"]
    cleaner = TranscriptCleaner(
        client=_build_client(llm_cfg, cleaner_cfg),
        model=cleaner_cfg["model"],
        temperature=cleaner_cfg.get("temperature", 0.3),
    )
    clean_res = cleaner.clean(stt_res.content)

    sum_cfg = steps_cfg["summarizer"]
    summarizer = TextSummarizer(
        client=_build_client(llm_cfg, sum_cfg),
        model=sum_cfg["model"],
        temperature=sum_cfg.get("temperature", 0.4),
    )
    sum_res = summarizer.summarize(clean_res.content)

    runs_root = cfg.get("output", {}).get("runs_dir", "data/runs")
    run_dir = Path(runs_root) / datetime.now().strftime("%Y%m%d_%H%M%S")
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "01_raw_transcript.txt").write_text(stt_res.content + "\n", encoding="utf-8")
    (run_dir / "02_cleaned_text.txt").write_text(clean_res.content + "\n", encoding="utf-8")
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