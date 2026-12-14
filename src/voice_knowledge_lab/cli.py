import argparse
import sys

from .pipeline import run_first_three_steps
from .schemas import PipelineStepError
from .speaker_overrides import CorrectionError, apply_corrections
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
        "--roster",
        default=None,
        help=(
            "Optional JSON roster naming the participants (object with a "
            "'names' list, or a bare list). Names are matched to detected "
            "speakers in order of first appearance; a mismatch never fails "
            "the run. Ignored when diarization is disabled."
        ),
    )
    parser.add_argument(
        "--stream",
        action="store_true",
        help=(
            "Run the live streaming pipeline (source/chunking/pipeline config "
            "sections) instead of the batch pipeline"
        ),
    )
    parser.add_argument(
        "--correct-run",
        default=None,
        metavar="RUN_DIR",
        help=(
            "Apply speaker corrections to an existing run directory (no model "
            "calls): merge the given --merge pairs into speaker_overrides.json "
            "and rewrite 02_cleaned_turns.json"
        ),
    )
    parser.add_argument(
        "--merge",
        action="append",
        default=[],
        metavar="OLD=CANONICAL",
        help=(
            "Speaker correction for --correct-run: two speaker values that are "
            "the same person (e.g. --merge SPEAKER_01=SPEAKER_02). Repeatable."
        ),
    )
    args = parser.parse_args()

    if args.correct_run is not None:
        pairs: dict[str, str] = {}
        for item in args.merge:
            if "=" not in item:
                parser.error(f"--merge expects OLD=CANONICAL, got {item!r}")
            old, canonical = item.split("=", 1)
            pairs[old.strip()] = canonical.strip()
        if not pairs:
            parser.error("--correct-run requires at least one --merge OLD=CANONICAL")
        try:
            corrected, overrides = apply_corrections(args.correct_run, pairs)
        except CorrectionError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            raise SystemExit(1)
        print(f"Corrected {len(corrected)} turns in: {args.correct_run}")
        print(f"Active overrides: {overrides}")
        return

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
        parser.error(
            "the following arguments are required: audio (or use --stream / --correct-run)"
        )

    try:
        result, run_dir = run_first_three_steps(
            audio_path=args.audio,
            config_path=args.config,
            language=args.language,
            roster_path=args.roster,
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