"""Unit tests for turn formation (turns.py).

Change add-speaker-turns-to-batch-pipeline, tasks 4.1-4.3: segmentation at
silences with a gap tolerance, never splitting a segment; label assignment by
majority overlap between segments and diarizer spans; and the constant-label
path producing output structurally identical to the multi-speaker one.
"""

import unittest

from voice_knowledge_lab.schemas import SpeakerSpan, SttSegment, Turn, WordTiming
from voice_knowledge_lab.turns import (
    CONSTANT_SPEAKER_LABEL,
    DEFAULT_GAP_TOLERANCE_SECONDS,
    DEFAULT_MAX_TURN_DURATION_SECONDS,
    DEFAULT_MIN_SPLIT_SPAN_SECONDS,
    assign_label,
    build_turns,
    split_segment_at_speaker_changes,
    split_segments,
)


def word(text: str, start: float, end: float) -> WordTiming:
    return WordTiming(word=text, start_seconds=start, end_seconds=end)


def worded_segment(text: str, words: list[WordTiming]) -> SttSegment:
    return SttSegment(
        start_seconds=words[0].start_seconds,
        end_seconds=words[-1].end_seconds,
        text=text,
        words=words,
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


class TestTurnDurationCap(unittest.TestCase):
    """Change fix-cleaned-turn-parsing-and-diarization-env, task 2.1."""

    def test_continuous_audio_produces_multiple_bounded_turns(self):
        # Ten contiguous 30s segments (gap 0s < any tolerance): 300s of speech
        # with no silence to split on. Without the cap this is one turn; with
        # a 60s cap it must become several bounded turns.
        segments = [
            seg(float(i) * 30.0, float(i) * 30.0 + 30.0, f"part {i}")
            for i in range(10)
        ]
        uncapped = build_turns(segments, max_turn_duration_seconds=None)
        self.assertEqual(len(uncapped), 1)  # the pre-cap failure mode
        turns = build_turns(segments, max_turn_duration_seconds=60.0)
        self.assertGreater(len(turns), 1)
        for turn in turns:
            self.assertLessEqual(turn.end_seconds - turn.start_seconds, 60.0 + 1e-9)
        self.assertEqual(
            " ".join(turn.text for turn in turns),
            " ".join(segment.text for segment in segments),
        )

    def test_cap_applies_with_speaker_detection_enabled(self):
        # One voice throughout (single span): the cap splits regardless.
        segments = [seg(0.0, 30.0, "a"), seg(30.0, 60.0, "b"), seg(60.0, 90.0, "c")]
        spans = [span(0.0, 100.0, "SPEAKER_A")]
        turns = build_turns(segments, spans=spans, max_turn_duration_seconds=60.0)
        self.assertEqual(len(turns), 2)
        self.assertEqual([t.speaker for t in turns], ["SPEAKER_A", "SPEAKER_A"])

    def test_oversized_single_segment_is_not_split(self):
        # Segments are never split, even by the cap.
        segments = [seg(0.0, 300.0, "one giant utterance")]
        turns = build_turns(segments, max_turn_duration_seconds=60.0)
        self.assertEqual(len(turns), 1)
        self.assertAlmostEqual(turns[0].end_seconds - turns[0].start_seconds, 300.0)

    def test_default_cap_is_120_seconds(self):
        self.assertEqual(DEFAULT_MAX_TURN_DURATION_SECONDS, 120.0)
        # 10 contiguous 30s segments split at the default cap: turns of 120s
        # hold 4 segments; 10 segments -> 3 turns (4 + 4 + 2).
        segments = [
            seg(float(i) * 30.0, float(i) * 30.0 + 30.0, f"part {i}")
            for i in range(10)
        ]
        turns = build_turns(segments)
        self.assertEqual(len(turns), 3)
        self.assertAlmostEqual(turns[0].end_seconds - turns[0].start_seconds, 120.0)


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


class TestSpeakerChangeSplitting(unittest.TestCase):
    """Tasks 11.2: split at label changes, flicker guard, word boundaries only."""

    def test_two_speaker_segment_splits_into_two(self):
        # Words 0-2 belong to A, words 3-5 to B; B's span lasts 3s (> threshold).
        words = [
            word("alpha", 0.0, 0.5),
            word("beta", 0.6, 1.0),
            word("gamma", 1.1, 1.5),
            word("delta", 2.0, 2.5),
            word("epsilon", 2.6, 3.0),
            word("zeta", 3.1, 3.5),
        ]
        segment = worded_segment("alpha beta gamma delta epsilon zeta", words)
        spans = [span(0.0, 1.6, "A"), span(1.9, 3.6, "B")]
        pieces = split_segment_at_speaker_changes(segment, spans)
        self.assertEqual(len(pieces), 2)
        self.assertEqual(pieces[0].text, "alpha beta gamma")
        self.assertEqual(pieces[1].text, "delta epsilon zeta")
        self.assertAlmostEqual(pieces[0].end_seconds, 1.5)
        self.assertAlmostEqual(pieces[1].start_seconds, 2.0)

    def test_split_pieces_feed_turn_formation(self):
        words = [
            word("alpha", 0.0, 0.5),
            word("beta", 0.6, 1.0),
            word("delta", 2.0, 2.5),
            word("epsilon", 2.6, 3.0),
        ]
        segment = worded_segment("alpha beta delta epsilon", words)
        spans = [span(0.0, 1.6, "A"), span(1.9, 3.6, "B")]
        pieces = split_segments([segment], spans)
        turns = build_turns(pieces, spans=spans, gap_tolerance_seconds=0.5)
        self.assertEqual([t.speaker for t in turns], ["A", "B"])
        self.assertEqual([t.text for t in turns], ["alpha beta", "delta epsilon"])

    def test_flicker_span_does_not_split(self):
        # A 0.2s B span inside a longer A region: below the 0.75s threshold,
        # the flicker group merges back and the segment stays whole.
        words = [
            word("one", 0.0, 0.4),
            word("two", 0.5, 0.9),
            word("three", 1.0, 1.4),
            word("four", 1.5, 1.9),
            word("five", 2.0, 2.4),
            word("six", 2.5, 2.9),
        ]
        segment = worded_segment("one two three four five six", words)
        spans = [
            span(0.0, 1.0, "A"),
            span(1.0, 1.2, "B"),  # 0.2s flicker
            span(1.2, 3.0, "A"),
        ]
        pieces = split_segment_at_speaker_changes(segment, spans)
        self.assertEqual(len(pieces), 1)
        self.assertEqual(pieces[0].text, "one two three four five six")

    def test_nested_spans_tie_breaks_to_specific_span(self):
        # pyannote emits nested refinement hypotheses: a long outer span and a
        # short inner span of another label. Words inside the inner span overlap
        # both equally; the more specific (shorter) span must win.
        words = [
            word("one", 0.0, 1.0),
            word("two", 2.0, 2.5),
            word("three", 2.6, 3.0),
            word("four", 5.0, 6.0),
        ]
        segment = worded_segment("one two three four", words)
        spans = [
            span(0.0, 7.0, "SPEAKER_OUTER"),   # 7.0s hypothesis
            span(1.8, 3.2, "SPEAKER_INNER"),   # nested, more specific
        ]
        pieces = split_segment_at_speaker_changes(segment, spans)
        self.assertEqual([p.text for p in pieces], ["one", "two three", "four"])
        labels = [assign_label(p, spans) for p in pieces]
        self.assertEqual(labels, ["SPEAKER_OUTER", "SPEAKER_INNER", "SPEAKER_OUTER"])

    def test_no_split_when_below_threshold_on_both_sides(self):
        # Default threshold sanity: a 0.5s genuine group still flickers away.
        self.assertLess(0.5, DEFAULT_MIN_SPLIT_SPAN_SECONDS)

    def test_wordless_segment_passes_through(self):
        segment = seg(0.0, 10.0, "no word timings here")
        pieces = split_segment_at_speaker_changes(segment, [span(0.0, 5.0, "A")])
        self.assertEqual(pieces, [segment])

    def test_empty_spans_pass_through(self):
        words = [word("x", 0.0, 0.5)]
        segment = worded_segment("x", words)
        self.assertEqual(split_segment_at_speaker_changes(segment, []), [segment])

    def test_no_word_is_cut(self):
        # Split must land between words: every piece's text is a whole-word
        # partition of the original, in order.
        words = [
            word("alpha", 0.0, 0.5),
            word("beta", 0.6, 1.0),
            word("gamma", 1.1, 1.5),
            word("delta", 2.0, 2.5),
            word("epsilon", 2.6, 3.0),
        ]
        segment = worded_segment("alpha beta gamma delta epsilon", words)
        spans = [span(0.0, 1.6, "A"), span(1.9, 3.6, "B")]
        pieces = split_segment_at_speaker_changes(segment, spans)
        joined = " ".join(piece.text for piece in pieces)
        self.assertEqual(joined, segment.text)

    def test_split_segments_applies_to_all(self):
        s1 = seg(0.0, 5.0, "wordless")
        words = [
            word("a", 10.0, 10.4),
            word("b", 11.0, 11.4),
            word("c", 12.0, 12.4),
            word("d", 12.5, 12.9),
        ]
        s2 = worded_segment("a b c d", words)
        spans = [span(10.0, 11.5, "A"), span(11.9, 13.5, "B")]
        pieces = split_segments([s1, s2], spans)
        self.assertEqual(pieces[0], s1)  # wordless passes through
        self.assertEqual([p.text for p in pieces[1:]], ["a b", "c d"])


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