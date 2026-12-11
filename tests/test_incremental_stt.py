"""Unit tests for incremental transcription (tasks 4.1-4.4)."""

import json
import tempfile
import unittest
from pathlib import Path

import numpy as np

from voice_knowledge_lab.incremental_stt import (
    RAW_LOG_FILENAME,
    IncrementalTranscriber,
    RawTranscriptLog,
    resume_from_log,
)
from voice_knowledge_lab.models import AudioChunk


class FakeSeg:
    def __init__(self, start, end, text):
        self.start = start
        self.end = end
        self.text = text


class FakeInfo:
    language = "it"


class FakeWhisper:
    """Stand-in for faster-whisper's WhisperModel.transcribe."""

    def __init__(self, segments_by_chunk):
        self.segments_by_chunk = segments_by_chunk
        self.calls = []

    def transcribe(self, audio, language=None, vad_filter=False):
        self.calls.append({"samples": len(audio), "language": language, "vad_filter": vad_filter})
        return iter(self.segments_by_chunk), FakeInfo()


def make_chunk(index, start_seconds, seconds=2.0, sr=16000):
    samples = np.full(int(sr * seconds), 0.1, dtype=np.float32)
    return AudioChunk.from_samples(index=index, samples=samples, sample_rate=sr, start_seconds=start_seconds)


class TestIncrementalSTTWorker(unittest.TestCase):
    """Task 4.1: transcribes each chunk as it arrives."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.log = RawTranscriptLog(Path(self.tmp.name) / RAW_LOG_FILENAME)

    def tearDown(self):
        self.tmp.cleanup()

    def test_transcribes_chunk_with_absolute_offsets(self):
        model = FakeWhisper([FakeSeg(0.5, 1.5, " ciao "), FakeSeg(1.5, 2.0, "mundo")])
        worker = IncrementalTranscriber(model, self.log, language="it", overlap_seconds=0.5)
        chunk = make_chunk(3, start_seconds=10.0)

        segments = worker.transcribe_chunk(chunk)

        self.assertEqual([s.text for s in segments], ["ciao", "mundo"])
        self.assertAlmostEqual(segments[0].start_seconds, 10.5)
        self.assertAlmostEqual(segments[0].end_seconds, 11.5)
        self.assertAlmostEqual(segments[1].end_seconds, 12.0)
        self.assertTrue(all(s.chunk_index == 3 for s in segments))
        self.assertEqual(segments[0].language, "it")
        # vad_filter is used for fine segmentation inside the chunk.
        self.assertTrue(model.calls[0]["vad_filter"])
        self.assertEqual(model.calls[0]["language"], "it")

    def test_overlap_duplicates_suppressed(self):
        # Chunk 1 repeats the tail of chunk 0 (overlap region [0, 0.5)).
        model = FakeWhisper([FakeSeg(0.0, 0.4, "tail dup"), FakeSeg(0.6, 1.8, "new text")])
        worker = IncrementalTranscriber(model, self.log, overlap_seconds=0.5)
        worker.transcribe_chunk(make_chunk(0, 0.0))
        self.log.append(type(self.log.read_all()[0])(chunk_index=0, start_seconds=0.0, end_seconds=2.0, text="tail dup", language="it"))
        # Simulate previous chunk having been transcribed through t=2.0.
        worker._last_end = 2.0

        segments = worker.transcribe_chunk(make_chunk(1, 1.5))
        self.assertEqual([s.text for s in segments], ["new text"])


class TestRawTranscriptLog(unittest.TestCase):
    """Task 4.2: append-only writer preserves order without overwriting."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / RAW_LOG_FILENAME

    def tearDown(self):
        self.tmp.cleanup()

    def test_appends_preserve_order(self):
        from voice_knowledge_lab.models import TranscriptSegment

        log = RawTranscriptLog(self.path)
        for i in range(3):
            log.append(TranscriptSegment(chunk_index=i, start_seconds=float(i), end_seconds=float(i) + 1, text=f"seg-{i}"))

        # Re-instantiate (as a restarted worker would) and append more.
        log2 = RawTranscriptLog(self.path)
        log2.append(TranscriptSegment(chunk_index=3, start_seconds=3.0, end_seconds=4.0, text="seg-3"))

        all_segments = RawTranscriptLog(self.path).read_all()
        self.assertEqual([s.text for s in all_segments], ["seg-0", "seg-1", "seg-2", "seg-3"])
        self.assertEqual([s.chunk_index for s in all_segments], [0, 1, 2, 3])

    def test_empty_log_reads_empty(self):
        self.assertEqual(RawTranscriptLog(self.path).read_all(), [])
        self.assertIs(RawTranscriptLog(self.path).last_segment(), None)


class TestResumeFromLog(unittest.TestCase):
    """Task 4.3: restart continues from the last written offset."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / RAW_LOG_FILENAME

    def tearDown(self):
        self.tmp.cleanup()

    def test_resume_state(self):
        from voice_knowledge_lab.models import TranscriptSegment

        self.assertEqual(resume_from_log(self.path), (-1, 0.0))

        log = RawTranscriptLog(self.path)
        log.append(TranscriptSegment(chunk_index=0, start_seconds=0.0, end_seconds=5.0, text="a"))
        log.append(TranscriptSegment(chunk_index=1, start_seconds=4.5, end_seconds=12.25, text="b"))
        self.assertEqual(resume_from_log(self.path), (1, 12.25))

    def test_restarted_worker_skips_processed_chunks(self):
        from voice_knowledge_lab.models import TranscriptSegment

        log = RawTranscriptLog(self.path)
        log.append(TranscriptSegment(chunk_index=0, start_seconds=0.0, end_seconds=5.0, text="a"))
        log.append(TranscriptSegment(chunk_index=1, start_seconds=4.5, end_seconds=12.25, text="b"))

        model = FakeWhisper([FakeSeg(0.0, 1.0, "fresh")])
        worker = IncrementalTranscriber(model, RawTranscriptLog(self.path))

        # Chunk already in the log: skipped, model not invoked for it.
        skipped = worker.transcribe_chunk(make_chunk(1, 10.0))
        self.assertEqual(skipped, [])
        self.assertEqual(model.calls, [])

        # Next chunk continues from the last written offset.
        out = worker.transcribe_chunk(make_chunk(2, 12.0))
        self.assertEqual(len(out), 1)
        self.assertAlmostEqual(out[0].start_seconds, 12.0)


class TestDocumentedLogFormat(unittest.TestCase):
    """Task 4.4: the documented raw log format matches the writer."""

    def test_documented_format_matches(self):
        from voice_knowledge_lab.models import TranscriptSegment

        tmp = tempfile.TemporaryDirectory()
        with tmp as name:
            path = Path(name) / RAW_LOG_FILENAME
            log = RawTranscriptLog(path)
            seg = TranscriptSegment(chunk_index=0, start_seconds=12.34, end_seconds=15.6, text="...", language="it")
            log.append(seg)

            line = path.read_text(encoding="utf-8").strip()
            written = json.loads(line)
            documented_keys = {"chunk_index", "start_seconds", "end_seconds", "text", "language"}
            self.assertEqual(set(written.keys()), documented_keys)
            self.assertEqual(written["start_seconds"], 12.34)

            # The docstring's JSON example has exactly the written keys.
            import re
            import voice_knowledge_lab.incremental_stt as mod

            match = re.search(r"\.\. code-block:: json\n\n((?:(?:    .*)?\n)+)", mod.__doc__)
            self.assertIsNotNone(match)
            example = json.loads(match.group(1))
            self.assertEqual(set(example.keys()), documented_keys)


if __name__ == "__main__":
    unittest.main()