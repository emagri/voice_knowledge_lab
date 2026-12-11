"""Unit tests for the streaming data models (task 1.3)."""

import unittest

import numpy as np

from voice_knowledge_lab.models import AudioChunk, CleanedSegment, TranscriptSegment


class TestAudioChunk(unittest.TestCase):
    def test_construct_and_roundtrip(self):
        sr = 16000
        samples = np.full(sr * 2, 0.25, dtype=np.float32)  # 2 seconds
        chunk = AudioChunk.from_samples(index=3, samples=samples, sample_rate=sr, start_seconds=10.0)

        self.assertEqual(chunk.index, 3)
        self.assertAlmostEqual(chunk.start_seconds, 10.0)
        self.assertAlmostEqual(chunk.end_seconds, 12.0)
        self.assertAlmostEqual(chunk.duration_seconds, 2.0)
        self.assertEqual(chunk.sample_rate, sr)
        self.assertEqual(chunk.samples.dtype, np.float32)
        self.assertTrue(np.array_equal(chunk.samples, samples))

        # JSON round-trip carries metadata (samples excluded); rebuild the array.
        payload = chunk.model_dump_json()
        restored = AudioChunk.model_validate_json(payload)
        self.assertEqual(restored.index, chunk.index)
        self.assertAlmostEqual(restored.start_seconds, chunk.start_seconds)
        self.assertAlmostEqual(restored.end_seconds, chunk.end_seconds)
        rebuilt = np.frombuffer(samples.tobytes(), dtype=np.float32)
        self.assertTrue(np.array_equal(rebuilt, samples))


class TestTranscriptSegment(unittest.TestCase):
    def test_construct_and_roundtrip(self):
        seg = TranscriptSegment(
            chunk_index=1,
            start_seconds=12.34,
            end_seconds=15.6,
            text="buongiorno a tutti",
            language="it",
        )
        restored = TranscriptSegment.model_validate_json(seg.model_dump_json())
        self.assertEqual(restored, seg)


class TestCleanedSegment(unittest.TestCase):
    def test_construct_and_roundtrip(self):
        seg = CleanedSegment(chunk_index=2, start_seconds=30.0, end_seconds=60.0, text="Ciao.")
        restored = CleanedSegment.model_validate_json(seg.model_dump_json())
        self.assertEqual(restored, seg)


if __name__ == "__main__":
    unittest.main()