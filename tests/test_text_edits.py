"""Unit tests for the manual-clean second pass (text_edits.py).

Change add-manual-text-editing, tasks 1.1-1.3: edits merge into
text_edits.json idempotently, the manual-cleaned view regenerates
deterministically from the cleaned turns (evidence untouched, no model
calls), edits compose with speaker overrides, out-of-range/empty edits are
rejected with nothing written, and edits never cross run boundaries.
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
from voice_knowledge_lab.speaker_overrides import apply_corrections
from voice_knowledge_lab.text_edits import (
    MANUAL_CLEANED_FILENAME,
    TEXT_EDITS_FILENAME,
    CorrectionError,
    apply_manual_clean,
    load_text_edits,
    merge_text_edits,
    regenerate_manual_cleaned_turns,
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
        # Pre-existing downstream artifacts that an edit must never touch.
        (run_dir / "03_summary.md").write_text("# summary\n", encoding="utf-8")
        (run_dir / "run_summary.json").write_text(
            json.dumps({"mode": "batch"}), encoding="utf-8"
        )
        return run_dir


class TestRecord(RunDirFixture):
    """Task 1.1: the edit record is an idempotent union with validation."""

    def test_same_edit_applied_twice_is_unchanged(self):
        run_dir = self.make_run_dir()
        apply_manual_clean(run_dir, {"1": "clean one corrected"})
        edits_first = (run_dir / TEXT_EDITS_FILENAME).read_text()
        view_first = (run_dir / MANUAL_CLEANED_FILENAME).read_text()
        apply_manual_clean(run_dir, {"1": "clean one corrected"})
        self.assertEqual((run_dir / TEXT_EDITS_FILENAME).read_text(), edits_first)
        self.assertEqual((run_dir / MANUAL_CLEANED_FILENAME).read_text(), view_first)

    def test_different_edits_union(self):
        run_dir = self.make_run_dir()
        apply_manual_clean(run_dir, {"0": "edited zero"})
        apply_manual_clean(run_dir, {"2": "edited two"})
        self.assertEqual(
            load_text_edits(run_dir), {"0": "edited zero", "2": "edited two"}
        )

    def test_empty_text_rejected_nothing_written(self):
        run_dir = self.make_run_dir()
        with self.assertRaises(CorrectionError):
            apply_manual_clean(run_dir, {"1": "   "})
        self.assertFalse((run_dir / TEXT_EDITS_FILENAME).exists())
        self.assertFalse((run_dir / MANUAL_CLEANED_FILENAME).exists())

    def test_bad_index_key_rejected(self):
        run_dir = self.make_run_dir()
        for bad_key in ("abc", "-1", "1.5", ""):
            with self.assertRaises(CorrectionError):
                merge_text_edits({}, {bad_key: "text"})

    def test_edit_out_of_range_rejected_nothing_written(self):
        run_dir = self.make_run_dir()
        with self.assertRaises(CorrectionError) as ctx:
            apply_manual_clean(run_dir, {"5": "too far"})
        message = str(ctx.exception)
        self.assertIn("5", message)
        self.assertIn("0-2", message)
        self.assertFalse((run_dir / TEXT_EDITS_FILENAME).exists())
        self.assertFalse((run_dir / MANUAL_CLEANED_FILENAME).exists())


class TestRegeneration(RunDirFixture):
    """Task 1.1: the view regenerates deterministically; evidence untouched."""

    def test_view_reflects_edit_text_only(self):
        run_dir = self.make_run_dir()
        manual, edits = apply_manual_clean(run_dir, {"1": "clean one corrected"})
        self.assertEqual(edits, {"1": "clean one corrected"})
        self.assertEqual(
            [t.text for t in manual],
            ["clean zero", "clean one corrected", "clean two"],
        )
        # Speakers, times and order preserved.
        self.assertEqual([t.speaker for t in manual], ["SPEAKER_A", "SPEAKER_B", "SPEAKER_A"])
        self.assertEqual([t.start_seconds for t in manual], [0.0, 30.0, 60.0])

    def test_regeneration_is_deterministic(self):
        run_dir = self.make_run_dir()
        apply_manual_clean(run_dir, {"0": "edited zero"})
        first = (run_dir / MANUAL_CLEANED_FILENAME).read_text()
        manual_again, _ = regenerate_manual_cleaned_turns(run_dir)
        second = json.dumps([t.model_dump() for t in manual_again], indent=2) + "\n"
        self.assertEqual(first, second)

    def test_raw_and_cleaned_untouched(self):
        run_dir = self.make_run_dir()
        raw_before = (run_dir / "01_raw_turns.jsonl").read_text()
        cleaned_before = (run_dir / "02_cleaned_turns.json").read_text()
        apply_manual_clean(run_dir, {"1": "clean one corrected"})
        self.assertEqual((run_dir / "01_raw_turns.jsonl").read_text(), raw_before)
        self.assertEqual((run_dir / "02_cleaned_turns.json").read_text(), cleaned_before)

    def test_summary_and_other_artifacts_unchanged(self):
        run_dir = self.make_run_dir()
        summary_before = (run_dir / "03_summary.md").read_text()
        run_summary_before = (run_dir / "run_summary.json").read_text()
        apply_manual_clean(run_dir, {"1": "clean one corrected"})
        self.assertEqual((run_dir / "03_summary.md").read_text(), summary_before)
        self.assertEqual((run_dir / "run_summary.json").read_text(), run_summary_before)

    def test_no_model_call_ever_happens(self):
        run_dir = self.make_run_dir()
        bombs = {}
        for name in (
            "build_stt_engine",
            "TranscriptCleaner",
            "TextSummarizer",
            "run_diarization",
        ):
            bombs[name] = mock.Mock(
                side_effect=AssertionError(f"{name} must not be invoked")
            )
        with mock.patch.multiple("voice_knowledge_lab.pipeline", **bombs, create=True):
            apply_manual_clean(run_dir, {"1": "clean one corrected"})
        for bomb in bombs.values():
            bomb.assert_not_called()

    def test_composes_with_speaker_overrides(self):
        run_dir = self.make_run_dir()
        apply_corrections(run_dir, {"SPEAKER_B": "SPEAKER_A"})
        manual, _ = apply_manual_clean(run_dir, {"2": "edited two"})
        self.assertEqual(
            [t.speaker for t in manual], ["SPEAKER_A", "SPEAKER_A", "SPEAKER_A"]
        )
        self.assertEqual(manual[2].text, "edited two")
        # 02 already carries the merge; the view carries merge + edit together.
        cleaned = json.loads((run_dir / "02_cleaned_turns.json").read_text())
        self.assertEqual({t["speaker"] for t in cleaned}, {"SPEAKER_A"})


class TestScoping(RunDirFixture):
    """Task 1.1: edits never carry across runs."""

    def test_second_run_unaffected_by_first_runs_edits(self):
        run_one = self.make_run_dir()
        run_two = self.make_run_dir()
        apply_manual_clean(run_one, {"0": "edited zero"})
        self.assertFalse((run_two / TEXT_EDITS_FILENAME).exists())
        self.assertFalse((run_two / MANUAL_CLEANED_FILENAME).exists())
        manual, edits = regenerate_manual_cleaned_turns(run_two)
        self.assertEqual(edits, {})
        self.assertEqual(
            [t.text for t in manual], ["clean zero", "clean one", "clean two"]
        )


class TestCliEntry(RunDirFixture):
    """Task 1.2: CLI records edits, regenerates the view, rejects bad input."""

    def _run_cli(self, run_dir, merges=(), edits=()):
        argv = ["voice-knowledge-lab", "--correct-run", str(run_dir)]
        for pair in merges:
            argv += ["--merge", pair]
        for item in edits:
            argv += ["--edit-turn", item]
        with mock.patch.object(sys, "argv", argv):
            with redirect_stdout(sys.stderr):  # keep test output quiet
                cli.main()

    def test_cli_records_edit_and_view(self):
        run_dir = self.make_run_dir()
        cleaned_before = (run_dir / "02_cleaned_turns.json").read_text()
        self._run_cli(run_dir, edits=["1=clean one corrected"])

        self.assertEqual(
            json.loads((run_dir / TEXT_EDITS_FILENAME).read_text()),
            {"1": "clean one corrected"},
        )
        view = json.loads((run_dir / MANUAL_CLEANED_FILENAME).read_text())
        self.assertEqual(view[1]["text"], "clean one corrected")
        self.assertEqual(view[0]["text"], "clean zero")
        # Evidence untouched.
        self.assertEqual((run_dir / "02_cleaned_turns.json").read_text(), cleaned_before)

    def test_cli_is_idempotent(self):
        run_dir = self.make_run_dir()
        self._run_cli(run_dir, edits=["1=clean one corrected"])
        edits_first = (run_dir / TEXT_EDITS_FILENAME).read_text()
        view_first = (run_dir / MANUAL_CLEANED_FILENAME).read_text()
        self._run_cli(run_dir, edits=["1=clean one corrected"])
        self.assertEqual((run_dir / TEXT_EDITS_FILENAME).read_text(), edits_first)
        self.assertEqual((run_dir / MANUAL_CLEANED_FILENAME).read_text(), view_first)

    def test_cli_repeatable_multiple_turns(self):
        run_dir = self.make_run_dir()
        self._run_cli(run_dir, edits=["0=edited zero", "2=edited two"])
        self.assertEqual(
            load_text_edits(run_dir), {"0": "edited zero", "2": "edited two"}
        )
        view = json.loads((run_dir / MANUAL_CLEANED_FILENAME).read_text())
        self.assertEqual(
            [t["text"] for t in view], ["edited zero", "clean one", "edited two"]
        )

    def test_cli_out_of_range_exits_and_writes_nothing(self):
        run_dir = self.make_run_dir()
        with mock.patch.object(
            sys,
            "argv",
            ["voice-knowledge-lab", "--correct-run", str(run_dir), "--edit-turn", "5=x"],
        ):
            with self.assertRaises(SystemExit) as ctx:
                cli.main()
        self.assertEqual(ctx.exception.code, 1)
        self.assertFalse((run_dir / TEXT_EDITS_FILENAME).exists())
        self.assertFalse((run_dir / MANUAL_CLEANED_FILENAME).exists())

    def test_cli_out_of_range_with_merge_writes_nothing(self):
        run_dir = self.make_run_dir()
        cleaned_before = (run_dir / "02_cleaned_turns.json").read_text()
        with mock.patch.object(
            sys,
            "argv",
            [
                "voice-knowledge-lab",
                "--correct-run",
                str(run_dir),
                "--merge",
                "SPEAKER_B=SPEAKER_A",
                "--edit-turn",
                "5=x",
            ],
        ):
            with self.assertRaises(SystemExit):
                cli.main()
        self.assertEqual((run_dir / "02_cleaned_turns.json").read_text(), cleaned_before)
        self.assertFalse((run_dir / TEXT_EDITS_FILENAME).exists())

    def test_cli_parse_errors_exit_two(self):
        for bad in ("abc=x", "3", "3.5=x"):
            run_dir = self.make_run_dir()
            with mock.patch.object(
                sys,
                "argv",
                ["voice-knowledge-lab", "--correct-run", str(run_dir), "--edit-turn", bad],
            ):
                with self.assertRaises(SystemExit) as ctx:
                    cli.main()
            self.assertEqual(ctx.exception.code, 2)
            self.assertFalse((run_dir / TEXT_EDITS_FILENAME).exists())

    def test_cli_requires_merge_or_edit(self):
        run_dir = self.make_run_dir()
        with mock.patch.object(
            sys, "argv", ["voice-knowledge-lab", "--correct-run", str(run_dir)]
        ):
            with self.assertRaises(SystemExit) as ctx:
                cli.main()
        self.assertEqual(ctx.exception.code, 2)

    def test_cli_merge_and_edit_compose_in_one_invocation(self):
        run_dir = self.make_run_dir()
        self._run_cli(run_dir, merges=["SPEAKER_B=SPEAKER_A"], edits=["2=edited two"])
        cleaned = json.loads((run_dir / "02_cleaned_turns.json").read_text())
        self.assertEqual({t["speaker"] for t in cleaned}, {"SPEAKER_A"})
        view = json.loads((run_dir / MANUAL_CLEANED_FILENAME).read_text())
        self.assertEqual({t["speaker"] for t in view}, {"SPEAKER_A"})
        self.assertEqual(view[2]["text"], "edited two")


if __name__ == "__main__":
    unittest.main()