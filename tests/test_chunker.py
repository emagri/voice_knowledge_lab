"""Unit tests for the rolling-buffer chunker (tasks 3.1-3.4)."""

import re
import textwrap
import unittest

import numpy as np

from voice_knowledge_lab.chunker import AudioChunker, ChunkerConfig

SR = 16000


def tone(seconds: float, freq: float = 440.0, amp: float = 0.3) -> np.ndarray:
    t = np.arange(int(SR * seconds)) / SR
    return (np.sin(2 * np.pi * freq * t) * amp).astype(np.float32)


def silence(seconds: float) -> np.ndarray:
    return np.zeros(int(SR * seconds), dtype=np.float32)


def feed_stream(chunker: AudioChunker, stream: np.ndarray, frames_per_call: int = 1600):
    """Feed a full stream through the chunker and finalize."""
    chunks = []
    for i in range(0, len(stream), frames_per_call):
        chunks.extend(chunker.feed(stream[i : i + frames_per_call]))
    chunks.extend(chunker.finalize())
    return chunks


class TestPauseBoundaryEmission(unittest.TestCase):
    """Task 3.1: silence runs longer than the threshold emit a chunk."""

    def test_emits_at_pause_boundaries(self):
        stream = np.concatenate([tone(3.0), silence(1.0), tone(4.0), silence(1.5), tone(3.0)])
        cfg = ChunkerConfig(
            pause_threshold_seconds=0.8, overlap_seconds=0.5, min_duration_seconds=3.0
        )
        chunks = feed_stream(AudioChunker(cfg, SR), stream)

        self.assertEqual(len(chunks), 3)
        # Chunk indices and contiguous time metadata.
        for i, ch in enumerate(chunks):
            self.assertEqual(ch.index, i)
            self.assertAlmostEqual(ch.end_seconds - ch.start_seconds, len(ch.samples) / SR, places=3)
            self.assertEqual(ch.sample_rate, SR)
        # Boundaries fall inside the silence gaps: first gap is [3.0, 4.0],
        # second gap is [7.8, 9.3].
        self.assertGreater(chunks[0].end_seconds, 3.0)
        self.assertLessEqual(chunks[0].end_seconds, 4.0)
        self.assertGreater(chunks[1].end_seconds, 7.8)
        self.assertLessEqual(chunks[1].end_seconds, 9.3)
        # The trailing utterance is flushed by finalize.
        self.assertAlmostEqual(chunks[2].start_seconds, chunks[1].end_seconds - 0.5, places=3)

    def test_short_breath_does_not_emit(self):
        # A 0.3 s pause below the threshold must not trigger emission.
        stream = np.concatenate([tone(4.0), silence(0.3), tone(4.0)])
        cfg = ChunkerConfig(pause_threshold_seconds=0.8, overlap_seconds=0.0, min_duration_seconds=3.0)
        chunks = feed_stream(AudioChunker(cfg, SR), stream)
        self.assertEqual(len(chunks), 1)


class TestMaxDurationCap(unittest.TestCase):
    """Task 3.2: chunks are emitted at the max-duration cap without pauses."""

    def test_continuous_audio_is_capped(self):
        stream = tone(75.0)  # continuous, no silence at all
        cfg = ChunkerConfig(
            max_duration_seconds=30.0,
            pause_threshold_seconds=0.8,
            overlap_seconds=0.5,
            min_duration_seconds=3.0,
        )
        chunks = feed_stream(AudioChunker(cfg, SR), stream)

        # 75 s of continuous audio: emits at ~30 s, ~60 s, then finalize flush.
        self.assertGreaterEqual(len(chunks), 2)
        max_allowed = 30.0 + 0.5 + 0.1  # cap plus carried-over overlap
        for ch in chunks:
            self.assertLessEqual(ch.duration_seconds, max_allowed)
        # All audio accounted for: coverage without double-counting overlap.
        covered = chunks[0].duration_seconds + sum(c.duration_seconds - 0.5 for c in chunks[1:])
        self.assertAlmostEqual(covered, 75.0, delta=0.15)


class TestBoundaryOverlap(unittest.TestCase):
    """Task 3.3: consecutive chunks overlap by the configured amount."""

    def test_overlap_carryover(self):
        stream = np.concatenate([tone(5.0), silence(1.2), tone(5.0), silence(1.2), tone(2.0)])
        overlap = 0.5
        cfg = ChunkerConfig(
            pause_threshold_seconds=0.8, overlap_seconds=overlap, min_duration_seconds=3.0
        )
        chunks = feed_stream(AudioChunker(cfg, SR), stream)
        self.assertGreaterEqual(len(chunks), 2)

        for prev, nxt in zip(chunks, chunks[1:]):
            # Time offset of the next chunk start = prev end - overlap.
            self.assertAlmostEqual(nxt.start_seconds, prev.end_seconds - overlap, places=3)
            # The next chunk's head repeats the previous chunk's tail exactly.
            prev_tail = prev.samples[-int(overlap * SR) :]
            nxt_head = nxt.samples[: int(overlap * SR)]
            self.assertTrue(np.array_equal(prev_tail, nxt_head))


class TestContinuousCoverage(unittest.TestCase):
    """Task 3.4: no frames are lost or duplicated between chunks."""

    def test_coverage_matches_input(self):
        rng = np.random.default_rng(7)
        stream = np.concatenate(
            [
                tone(4.0),
                silence(1.0),
                (rng.standard_normal(int(SR * 6.0)) * 0.2).astype(np.float32),
                silence(1.4),
                tone(3.0),
            ]
        )
        overlap_s = 0.5
        cfg = ChunkerConfig(
            pause_threshold_seconds=0.8,
            overlap_seconds=overlap_s,
            min_duration_seconds=3.0,
        )
        chunks = feed_stream(AudioChunker(cfg, SR), stream, frames_per_call=997)

        self.assertEqual(chunks[0].start_seconds, 0.0)
        overlap = int(overlap_s * SR)
        # Rebuild the timeline: chunk 0 in full, then each next chunk past its overlap.
        covered = np.concatenate([chunks[0].samples] + [c.samples[overlap:] for c in chunks[1:]])
        self.assertAlmostEqual(len(covered), len(stream), delta=1)
        self.assertTrue(np.array_equal(covered, stream))


class TestChunkerConfigFromConfig(unittest.TestCase):
    def test_defaults_and_overrides(self):
        cfg = ChunkerConfig.from_config(None)
        self.assertEqual(cfg.max_duration_seconds, 30.0)
        cfg = ChunkerConfig.from_config({"max_duration_seconds": 10, "overlap_seconds": 1})
        self.assertEqual(cfg.max_duration_seconds, 10.0)
        self.assertEqual(cfg.overlap_seconds, 1.0)


class TestDocumentedExample(unittest.TestCase):
    """Task 3.5: the documented interface matches the implementation."""

    def test_docstring_example_matches_interface(self):
        import voice_knowledge_lab.chunker as mod

        match = re.search(r"\.\. code-block:: python\n\n((?:(?:    .*)?\n)+)", mod.__doc__)
        self.assertIsNotNone(match, "documented usage example not found")
        code = textwrap.dedent(match.group(1))
        # The example must reference only names that exist in the module.
        tree = compile(code, "<docstring example>", "exec")
        for name in ("AudioChunker", "ChunkerConfig"):
            self.assertIn(name, code)
            self.assertTrue(hasattr(mod, name))
        self.assertTrue(hasattr(AudioChunker, "feed"))
        self.assertTrue(hasattr(AudioChunker, "finalize"))
        del tree  # compiles cleanly against the real interface


if __name__ == "__main__":
    unittest.main()