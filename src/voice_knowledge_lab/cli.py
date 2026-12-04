import argparse
from .pipeline import run_first_three_steps


def main() -> None:
    parser = argparse.ArgumentParser(description="Run STT -> Clean -> Summarize pipeline.")
    parser.add_argument("audio", help="Path to input audio file (.wav, .mp3, .m4a)")
    parser.add_argument("--config", default="config/pipeline.yaml", help="Path to YAML config")
    parser.add_argument("--language", default=None, help="Optional language code (e.g., en, it)")
    args = parser.parse_args()

    result, run_dir = run_first_three_steps(
        audio_path=args.audio,
        config_path=args.config,
        language=args.language,
    )
    print(f"Saved artifacts to: {run_dir}")
    print(f"Timings (s): {result.timings_seconds}")
    print("\n--- SUMMARY ---\n")
    print(result.summary)


if __name__ == "__main__":
    main()