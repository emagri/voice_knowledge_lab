"""Unit tests for turn formation (turns.py).

Change add-speaker-turns-to-batch-pipeline, tasks 4.1-4.3: segmentation at
silences with a gap tolerance, never splitting a segment; label assignment by
majority overlap between segments and diarizer spans; and the constant-label
path producing output structurally identical to the multi-speaker one.
"""

import unittest

from voice_knowledge_lab.schemas import SpeakerSpan, SttSegment, Turn
from voice_knowledge_lab.turns import (
    CONSTANT_SPEAKER_LABEL,
    DEFAULT_GAP_TOLERANCE_SECONDS,
    assign_label,
    build_turns,
)


def seg(start: float, end: float, text: str = "x") -> SttSegment:
    return SttSegment(start_seconds=start, end_seconds=end, text=text)


def span(start: float, end: float, label: str) -> SpeakerSpan:
    return SpeakerSpan(start_seconds=start, end_seconds=end, label=label)


class TestSegmentation(unittest.TestCase):
    """Task 4.1."""

    def test_single_speaker_recording_produces_several_turns(self):
        # One speaker, three speech passages separated by long silences.
        segments = [seg(0.0, 5.0, "one"), seg(20.0, 25.0, "two"), seg(40.0, 44.0, "three")]
        turns = build_turns(segments)
        self.assertEqual(len(turns), 3)
        self.assertEqual([t.text for t in turns], ["one", "two", "three"])
        self.assertEqual([t.index for t in turns], [0, 1, 2])
        for turn in turns:
            self.assertEqual(turn.speaker, CONSTANT_SPEAKER_LABEL)

    def test_consecutive_same_speaker_segments_merge(self):
        # Gap of 1.0s (< default tolerance) between two segments: one turn.
        segments = [seg(0.0, 5.0, "hello"), seg(6.0, 9.0, "world")]
        turns = build_turns(segments)
        self.assertEqual(len(turns), 1)
        self.assertEqual(turns[0].text, "hello world")
        self.assertAlmostEqual(turns[0].start_seconds, 0.0)
        self.assertAlmostEqual(turns[0].end_seconds, 9.0)

    def test_silence_longer_than_tolerance_forces_new_turn(self):
        gap = DEFAULT_GAP_TOLERANCE_SECONDS + 1.0
        segments = [seg(0.0, 5.0, "first"), seg(5.0 + gap, 9.0, "second")]
        turns = build_turns(segments)
        self.assertEqual(len(turns), 2)

    def test_custom_gap_tolerance(self):
        # 3s gap: merges at a 5s tolerance, splits at 1s.
        segments = [seg(0.0, 5.0, "a"), seg(8.0, 10.0, "b")]
        self.assertEqual(len(build_turns(segments, gap_tolerance_seconds=5.0)), 1)
        self.assertEqual(len(build_turns(segments, gap_tolerance_seconds=1.0)), 2)

    def test_segment_is_never_split(self):
        # A long segment spanning the tolerance boundary stays whole.
        segments = [seg(0.0, 30.0, "long utterance")]
        turns = build_turns(segments, gap_tolerance_seconds=1.0)
        self.assertEqual(len(turns), 1)
        self.assertEqual(turns[0].text, "long utterance")
        self.assertAlmostEqual(turns[0].end_seconds - turns[0].start_seconds, 30.0)

    def test_unordered_segments_are_sorted(self):
        segments = [seg(10.0, 12.0, "b"), seg(0.0, 2.0, "a")]
        turns = build_turns(segments)
        self.assertEqual([t.text for t in turns], ["a", "b"])

    def test_empty_input(self):
        self.assertEqual(build_turns([]), [])


class TestLabelAssignment(unittest.TestCase):
    """Task 4.2."""

    def test_majority_label_wins(self):
        # Segment 1.0-11.0: 8s inside SPEAKER_A's span, 2s inside SPEAKER_B's.
        segments = [seg(1.0, 11.0, "straddling")]
        spans = [span(0.0, 9.0, "SPEAKER_A"), span(9.0, 20.0, "SPEAKER_B")]
        turns = build_turns(segments, spans=spans)
        self.assertEqual(len(turns), 1)
        self.assertEqual(turns[0].speaker, "SPEAKER_A")

    def test_half_and_half_segment_assigned_without_error(self):
        segments = [seg(0.0, 10.0, "even")]
        spans = [span(0.0, 5.0, "SPEAKER_A"), span(5.0, 10.0, "SPEAKER_B")]
        turns = build_turns(segments, spans=spans)
        self.assertEqual(len(turns), 1)
        self.assertIn(turns[0].speaker, ("SPEAKER_A", "SPEAKER_B"))

    def test_assign_label_no_overlap_returns_none(self):
        self.assertIsNone(assign_label(seg(50.0, 55.0, "gap"), [span(0.0, 10.0, "A")]))
        self.assertIsNone(assign_label(seg(0.0, 5.0, "x"), []))

    def test_two_voices_two_labels(self):
        segments = [
            seg(0.0, 5.0, "voice one"),
            seg(10.0, 15.0, "voice two"),
            seg(20.0, 25.0, "voice one again"),
        ]
        spans = [span(0.0, 7.0, "SPEAKER_A"), span(8.0, 17.0, "SPEAKER_B"), span(18.0, 26.0, "SPEAKER_A")]
        turns = build_turns(segments, spans=spans)
        self.assertEqual([t.speaker for t in turns], ["SPEAKER_A", "SPEAKER_B", "SPEAKER_A"])

    def test_same_voice_segments_merge_into_one_turn(self):
        # Same label, small gap: one turn.
        segments = [seg(0.0, 5.0, "a"), seg(6.0, 9.0, "b")]
        spans = [span(0.0, 10.0, "SPEAKER_A")]
        turns = build_turns(segments, spans=spans)
        self.assertEqual(len(turns), 1)
        self.assertEqual(turns[0].speaker, "SPEAKER_A")

    def test_label_change_forces_new_turn_even_without_gap(self):
        segments = [seg(0.0, 5.0, "a"), seg(5.0, 9.0, "b")]
        spans = [span(0.0, 5.0, "SPEAKER_A"), span(5.0, 10.0, "SPEAKER_B")]
        turns = build_turns(segments, spans=spans)
        self.assertEqual(len(turns), 2)


class TestConstantLabelPath(unittest.TestCase):
    """Task 4.3: detection disabled -> constant label, same structure."""

    def test_every_turn_carries_the_constant_label(self):
        segments = [seg(0.0, 5.0, "a"), seg(20.0, 25.0, "b")]
        turns = build_turns(segments, spans=None)
        self.assertTrue(turns)
        self.assertEqual({t.speaker for t in turns}, {CONSTANT_SPEAKER_LABEL})

    def test_structurally_identical_to_multi_speaker_output(self):
        # A single-speaker run (detection off) and a two-speaker run produce
        # the same model type and field set; consumers never branch on config.
        single = build_turns([seg(0.0, 5.0, "solo")], spans=None)
        multi = build_turns(
            [seg(0.0, 5.0, "one"), seg(10.0, 15.0, "two")],
            spans=[span(0.0, 6.0, "SPEAKER_A"), span(9.0, 16.0, "SPEAKER_B")],
        )
        self.assertIsInstance(single[0], Turn)
        self.assertIsInstance(multi[0], Turn)
        self.assertEqual(set(single[0].model_dump()), set(multi[0].model_dump()))
        self.assertEqual(Turn.model_fields.keys(), single[0].model_fields.keys())


if __name__ == "__main__":
    unittest.main()