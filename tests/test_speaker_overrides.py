"""Unit tests for the speaker-overrides second pass (speaker_overrides.py).

Change add-speaker-turns-to-batch-pipeline, tasks 9.1-9.3: corrections merge
labels without any model inference, the CLI entry point rewrites the cleaned
list idempotently, and overrides never cross run boundaries.
"""

import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from voice_knowledge_lab import cli
from voice_knowledge_lab.schemas import Turn
from voice_knowledge_lab.speaker_overrides import (
    CorrectionError,
    apply_corrections,
    load_overrides,
    regenerate_cleaned_turns,
)


def make_turn(index: int, speaker: str, text: str) -> Turn:
    return Turn(
        index=index,
        start_seconds=float(index) * 30.0,
        end_seconds=float(index) * 30.0 + 10.0,
        speaker=speaker,
        text=text,
    )


RAW_TURNS = [
    make_turn(0, "SPEAKER_A", "raw zero"),
    make_turn(1, "SPEAKER_B", "raw one"),
    make_turn(2, "SPEAKER_A", "raw two"),
]
CLEANED_TURNS = [
    make_turn(0, "SPEAKER_A", "clean zero"),
    make_turn(1, "SPEAKER_B", "clean one"),
    make_turn(2, "SPEAKER_A", "clean two"),
]


class RunDirFixture(unittest.TestCase):
    def make_run_dir(self) -> Path:
        tmp = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(tmp, ignore_errors=True))
        run_dir = Path(tmp) / "run"
        run_dir.mkdir()
        with (run_dir / "01_raw_turns.jsonl").open("w", encoding="utf-8") as f:
            for turn in RAW_TURNS:
                f.write(turn.model_dump_json() + "\n")
        (run_dir / "02_cleaned_turns.json").write_text(
            json.dumps([t.model_dump() for t in CLEANED_TURNS], indent=2),
            encoding="utf-8",
        )
        return run_dir


class TestRegeneration(RunDirFixture):
    """Task 9.1: merged label unifies turns; no model calls."""

    def test_merged_label_unifies_both_speaker_sets(self):
        run_dir = self.make_run_dir()
        corrected, overrides = apply_corrections(run_dir, {"SPEAKER_B": "SPEAKER_A"})
        self.assertEqual(overrides, {"SPEAKER_B": "SPEAKER_A"})
        self.assertEqual(
            [t.speaker for t in corrected],
            ["SPEAKER_A", "SPEAKER_A", "SPEAKER_A"],
        )
        # Text stays cleaned; times and order untouched.
        self.assertEqual([t.text for t in corrected], ["clean zero", "clean one", "clean two"])
        self.assertEqual([t.start_seconds for t in corrected], [0.0, 30.0, 60.0])

    def test_no_model_call_ever_happens(self):
        run_dir = self.make_run_dir()
        bombs = {}
        for name in (
            "SpeechToTextEngine",
            "TranscriptCleaner",
            "TextSummarizer",
            "run_diarization",
        ):
            bombs[name] = mock.Mock(
                side_effect=AssertionError(f"{name} must not be invoked")
            )
        with mock.patch.multiple("voice_knowledge_lab.pipeline", **bombs, create=True):
            apply_corrections(run_dir, {"SPEAKER_B": "SPEAKER_A"})
        for bomb in bombs.values():
            bomb.assert_not_called()

    def test_raw_turns_and_diarization_untouched(self):
        run_dir = self.make_run_dir()
        raw_before = (run_dir / "01_raw_turns.jsonl").read_text()
        apply_corrections(run_dir, {"SPEAKER_B": "SPEAKER_A"})
        self.assertEqual((run_dir / "01_raw_turns.jsonl").read_text(), raw_before)

    def test_self_mapping_rejected(self):
        run_dir = self.make_run_dir()
        with self.assertRaises(CorrectionError):
            apply_corrections(run_dir, {"SPEAKER_A": "SPEAKER_A"})

    def test_inconsistent_cleaned_count_rejected(self):
        run_dir = self.make_run_dir()
        (run_dir / "02_cleaned_turns.json").write_text(
            json.dumps([t.model_dump() for t in CLEANED_TURNS[:2]]), encoding="utf-8"
        )
        with self.assertRaises(CorrectionError):
            regenerate_cleaned_turns(run_dir)


class TestCliEntry(RunDirFixture):
    """Task 9.2: CLI rewrites 02, writes overrides, idempotent."""

    def _run_cli(self, run_dir, merges):
        argv = ["voice-knowledge-lab", "--correct-run", str(run_dir)]
        for pair in merges:
            argv += ["--merge", pair]
        with mock.patch.object(sys, "argv", argv):
            with redirect_stdout(sys.stderr):  # keep test output quiet
                cli.main()

    def test_cli_rewrites_and_is_idempotent(self):
        run_dir = self.make_run_dir()
        self._run_cli(run_dir, ["SPEAKER_B=SPEAKER_A"])

        overrides_path = run_dir / "speaker_overrides.json"
        self.assertTrue(overrides_path.exists())
        self.assertEqual(
            json.loads(overrides_path.read_text()), {"SPEAKER_B": "SPEAKER_A"}
        )
        cleaned = json.loads((run_dir / "02_cleaned_turns.json").read_text())
        self.assertEqual(
            [t["speaker"] for t in cleaned],
            ["SPEAKER_A", "SPEAKER_A", "SPEAKER_A"],
        )

        cleaned_after_first = (run_dir / "02_cleaned_turns.json").read_text()
        overrides_after_first = overrides_path.read_text()

        # Run the exact same correction again: nothing changes.
        self._run_cli(run_dir, ["SPEAKER_B=SPEAKER_A"])
        self.assertEqual(
            (run_dir / "02_cleaned_turns.json").read_text(), cleaned_after_first
        )
        self.assertEqual(overrides_path.read_text(), overrides_after_first)

    def test_cli_merges_with_existing_overrides(self):
        run_dir = self.make_run_dir()
        self._run_cli(run_dir, ["SPEAKER_B=SPEAKER_A"])
        self._run_cli(run_dir, ["SPEAKER_C=SPEAKER_A"])
        self.assertEqual(
            load_overrides(run_dir), {"SPEAKER_B": "SPEAKER_A", "SPEAKER_C": "SPEAKER_A"}
        )

    def test_cli_requires_merge_pairs(self):
        run_dir = self.make_run_dir()
        with mock.patch.object(
            sys, "argv", ["voice-knowledge-lab", "--correct-run", str(run_dir)]
        ):
            with self.assertRaises(SystemExit):
                cli.main()

    def test_cli_reports_missing_run_dir(self):
        empty = Path(tempfile.mkdtemp()) / "nope"
        with mock.patch.object(
            sys,
            "argv",
            [
                "voice-knowledge-lab",
                "--correct-run",
                str(empty),
                "--merge",
                "A=B",
            ],
        ):
            with self.assertRaises(SystemExit) as ctx:
                cli.main()
        self.assertEqual(ctx.exception.code, 1)


class TestScoping(RunDirFixture):
    """Task 9.3: corrections never carry across runs."""

    def test_second_run_unaffected_by_first_runs_overrides(self):
        run_one = self.make_run_dir()
        run_two = self.make_run_dir()

        apply_corrections(run_one, {"SPEAKER_B": "SPEAKER_A"})

        # Run two has no overrides file of its own and regenerates unchanged.
        self.assertFalse((run_two / "speaker_overrides.json").exists())
        corrected, overrides = regenerate_cleaned_turns(run_two)
        self.assertEqual(overrides, {})
        self.assertEqual(
            [t.speaker for t in corrected], ["SPEAKER_A", "SPEAKER_B", "SPEAKER_A"]
        )


if __name__ == "__main__":
    unittest.main()