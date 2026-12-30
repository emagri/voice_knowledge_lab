import argparse
import shutil
import sys
import tempfile
from pathlib import Path

from .media_resolver import (
    MUSIC_TARGET,
    default_download_path,
    is_url,
    resolve_media_to_mp3,
)
from .pipeline import load_config, run_first_three_steps
from .stt import STT_ENGINES
from .schemas import PipelineStepError
from .speaker_overrides import CorrectionError, apply_corrections, load_run_turns
from .streaming_pipeline import run_streaming_pipeline
from .text_edits import (
    MANUAL_CLEANED_FILENAME,
    TEXT_EDITS_FILENAME,
    apply_manual_clean,
    validate_edit_indices,
)

# Per-mode option table (change rationalize-modes-and-target-language):
# each mode requires exactly the input it uses and allows only the options
# that apply to it. Inapplicable options are rejected with a clear error,
# never silently ignored.
MODE_TABLE = {
    "batch": {
        "input": "required",  # a file/text/URL path
        "options": (
            "language",
            "roster",
            "target_language",
            "stt_engine",
            "diarization",
        ),
    },
    "stream": {
        "input": "none",  # the source comes from the configuration
        "options": ("language",),
    },
    "download": {
        "input": "url-only",  # resolve a URL to a local MP3 and stop
        "options": ("output",),
    },
}


def _flag_name(option: str) -> str:
    return "--" + option.replace("_", "-")


def _validate_mode(parser: argparse.ArgumentParser, args: argparse.Namespace) -> None:
    """Reject inapplicable options/inputs for the selected mode (exits 2)."""
    mode_cfg = MODE_TABLE[args.mode]
    provided = {
        "language": args.language is not None,
        "roster": args.roster is not None,
        "target_language": args.target_language is not None,
        "stt_engine": args.stt_engine is not None,
        "diarization": args.diarization is not None,
        "output": args.output is not None,
    }
    for option, given in provided.items():
        if given and option not in mode_cfg["options"]:
            parser.error(
                f"{_flag_name(option)} does not apply to --mode {args.mode}"
            )
    input_kind = mode_cfg["input"]
    if input_kind == "required" and not args.audio:
        parser.error(
            "the following arguments are required: audio "
            "(or use --mode stream / --correct-run)"
        )
    if input_kind == "none" and args.audio:
        parser.error(
            f"--mode {args.mode} takes no input; the stream source comes "
            "from the configuration"
        )
    if input_kind == "url-only":
        if not args.audio:
            parser.error(f"--mode {args.mode} requires a URL input")
        if not is_url(args.audio):
            parser.error(
                f"--mode {args.mode} applies to URL inputs only; "
                f"{args.audio!r} is a local file"
            )


def main() -> None:
    parser = argparse.ArgumentParser(description="Run STT -> Clean -> Summarize pipeline.")
    parser.add_argument(
        "audio",
        nargs="?",
        default=None,
        help=(
            "Path to input audio file (.wav, .mp3, .m4a), a text file, or an "
            "http(s) media URL (resolved to a local MP3 first); required for "
            "batch and download modes"
        ),
    )
    parser.add_argument("--config", default="config/pipeline.yaml", help="Path to YAML config")
    parser.add_argument(
        "--mode",
        choices=tuple(MODE_TABLE),
        default="batch",
        help=(
            "Ingestion mode: batch (default, STT -> Clean -> Summarize), "
            "stream (live streaming pipeline), or download (resolve a URL to "
            "a local MP3 and stop)"
        ),
    )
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
        "--target-language",
        choices=("en", "it"),
        default=None,
        help=(
            "Language of the summary for batch runs (default: en). "
            "Transcription and cleaning stay in the input's original language."
        ),
    )
    parser.add_argument(
        "--stt-engine",
        choices=STT_ENGINES,
        default=None,
        help=(
            "Batch transcription engine (faster-whisper or tinyasr; default: "
            "stt.engine from the config). Batch mode only - rejected in "
            "stream and download modes; streaming stays on faster-whisper."
        ),
    )
    parser.add_argument(
        "--diarization",
        choices=("on", "off"),
        default=None,
        help=(
            "Speaker diarization for the batch run, overriding the "
            "configuration's diarization.enabled setting. Batch mode only."
        ),
    )
    parser.add_argument(
        "--output",
        default=None,
        metavar="PATH",
        help=(
            "Destination MP3 path for --mode download (default: "
            "output.downloads_dir from the config, 'data/downloads', named "
            "after the media title)"
        ),
    )
    parser.add_argument(
        "--correct-run",
        default=None,
        metavar="RUN_DIR",
        help=(
            "Apply post-hoc corrections to an existing run directory (no model "
            "calls): --merge pairs into speaker_overrides.json (rewriting "
            "02_cleaned_turns.json) and/or --edit-turn text edits into "
            "text_edits.json (regenerating 03_manual_cleaned_turns.json)"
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
    parser.add_argument(
        "--edit-turn",
        action="append",
        default=[],
        metavar="N=TEXT",
        help=(
            'Manual text correction for --correct-run: replace the text of '
            'turn N (e.g. --edit-turn 3="corrected words"). Records the edit '
            "in text_edits.json and regenerates 03_manual_cleaned_turns.json. "
            "Repeatable."
        ),
    )
    args = parser.parse_args()

    # Post-hoc corrections operate on an existing run directory, outside the
    # mode system: they take precedence and the mode does not apply to them.
    if args.correct_run is not None:
        pairs: dict[str, str] = {}
        for item in args.merge:
            if "=" not in item:
                parser.error(f"--merge expects OLD=CANONICAL, got {item!r}")
            old, canonical = item.split("=", 1)
            pairs[old.strip()] = canonical.strip()
        edits: dict[str, str] = {}
        for item in args.edit_turn:
            if "=" not in item:
                parser.error(f"--edit-turn expects N=TEXT, got {item!r}")
            index, text = item.split("=", 1)
            index = index.strip()
            if not index.isdigit():
                parser.error(
                    f"--edit-turn expects a non-negative integer turn index, "
                    f"got {index!r}"
                )
            edits[index] = text.strip()
        if not pairs and not edits:
            parser.error(
                "--correct-run requires at least one --merge OLD=CANONICAL "
                "or --edit-turn N=TEXT"
            )
        # Validate the text edits against the run before applying anything, so
        # a rejected edit (out-of-range index) leaves every artifact untouched
        # even when --merge pairs are applied in the same invocation.
        if edits:
            try:
                raw_turns, cleaned_turns = load_run_turns(args.correct_run)
                validate_edit_indices(
                    edits, len(cleaned_turns) if cleaned_turns else len(raw_turns)
                )
            except CorrectionError as exc:
                print(f"ERROR: {exc}", file=sys.stderr)
                raise SystemExit(1)
        if pairs:
            try:
                corrected, overrides = apply_corrections(args.correct_run, pairs)
            except CorrectionError as exc:
                print(f"ERROR: {exc}", file=sys.stderr)
                raise SystemExit(1)
            print(f"Corrected {len(corrected)} turns in: {args.correct_run}")
            print(f"Active overrides: {overrides}")
        if edits:
            try:
                manual_turns, recorded = apply_manual_clean(args.correct_run, edits)
            except CorrectionError as exc:
                print(f"ERROR: {exc}", file=sys.stderr)
                raise SystemExit(1)
            for index in edits:
                print(f"Recorded edit for turn {index}: {recorded[index]!r}")
            print(
                f"Recorded {len(recorded)} text edit(s) in {TEXT_EDITS_FILENAME}; "
                f"regenerated {MANUAL_CLEANED_FILENAME} ({len(manual_turns)} turns) "
                f"in: {args.correct_run}"
            )
        return

    _validate_mode(parser, args)

    if args.mode == "stream":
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

    if args.mode == "download":
        downloads_dir = Path(
            load_config(args.config).get("output", {}).get("downloads_dir", "data/downloads")
        )
        try:
            with tempfile.TemporaryDirectory(prefix="vkl_dl_") as tmp:
                resolved = resolve_media_to_mp3(
                    args.audio, Path(tmp) / "download.mp3", target=MUSIC_TARGET
                )
                if args.output is not None:
                    destination = Path(args.output)
                    destination.parent.mkdir(parents=True, exist_ok=True)
                else:
                    destination = default_download_path(downloads_dir, resolved.title)
                    destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(resolved.path), str(destination))
        except Exception as exc:  # noqa: BLE001 - CLI boundary
            print(f"ERROR: could not download {args.audio}: {exc}", file=sys.stderr)
            raise SystemExit(1)
        print(f"Saved MP3 to: {destination}")
        return

    # Batch mode (the default): full pipeline on the given input.
    try:
        result, run_dir = run_first_three_steps(
            audio_path=args.audio,
            config_path=args.config,
            language=args.language,
            roster_path=args.roster,
            target_language=args.target_language,
            stt_engine=args.stt_engine,
            diarization=args.diarization,
        )
    except PipelineStepError as exc:
        where = f"step '{exc.step_name}'"
        if exc.chunk_index is not None:
            where += f", chunk {exc.chunk_index}"
        print(f"ERROR: pipeline failed at {where}: {exc.cause}", file=sys.stderr)
        if exc.run_dir is not None:
            print(f"Partial artifacts (if any): {exc.run_dir}", file=sys.stderr)
        if getattr(exc.cause, "url", None):
            # Media resolution failure: name the offending URL explicitly.
            print(f"Failed URL: {exc.cause.url}", file=sys.stderr)
        raise SystemExit(1)
    print(f"Saved artifacts to: {run_dir}")
    print(f"Timings (s): {result.timings_seconds}")
    print("\n--- SUMMARY ---\n")
    print(result.summary)


if __name__ == "__main__":
    main()