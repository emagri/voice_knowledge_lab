import argparse
import sys

from .pipeline import run_first_three_steps
from .schemas import PipelineStepError
from .streaming_pipeline import run_streaming_pipeline


def main() -> None:
    parser = argparse.ArgumentParser(description="Run STT -> Clean -> Summarize pipeline.")
    parser.add_argument(
        "audio",
        nargs="?",
        default=None,
        help="Path to input audio file (.wav, .mp3, .m4a); required unless --stream",
    )
    parser.add_argument("--config", default="config/pipeline.yaml", help="Path to YAML config")
    parser.add_argument("--language", default=None, help="Optional language code (e.g., en, it)")
    parser.add_argument(
        "--stream",
        action="store_true",
        help=(
            "Run the live streaming pipeline (source/chunking/pipeline config "
            "sections) instead of the batch pipeline"
        ),
    )
    args = parser.parse_args()

    if args.stream:
        run_dir, summary = run_streaming_pipeline(
            config_path=args.config,
            language=args.language,
        )
        print(f"Saved artifacts to: {run_dir}")
        lag = summary.get("lag", {})
        print(
            "Stream time (s): "
            f"{lag.get('stream_time_seconds')} | "
            "final lag per stage (s): "
            + ", ".join(
                f"{stage}={lag[stage]['lag_seconds']}"
                for stage in ("chunker", "stt", "cleaner")
                if stage in lag
            )
        )
        return

    if not args.audio:
        parser.error("the following arguments are required: audio (or use --stream)")

    try:
        result, run_dir = run_first_three_steps(
            audio_path=args.audio,
            config_path=args.config,
            language=args.language,
        )
    except PipelineStepError as exc:
        where = f"step '{exc.step_name}'"
        if exc.chunk_index is not None:
            where += f", chunk {exc.chunk_index}"
        print(f"ERROR: pipeline failed at {where}: {exc.cause}", file=sys.stderr)
        if exc.run_dir is not None:
            print(f"Partial artifacts (if any): {exc.run_dir}", file=sys.stderr)
        raise SystemExit(1)
    print(f"Saved artifacts to: {run_dir}")
    print(f"Timings (s): {result.timings_seconds}")
    print("\n--- SUMMARY ---\n")
    print(result.summary)


if __name__ == "__main__":
    main()