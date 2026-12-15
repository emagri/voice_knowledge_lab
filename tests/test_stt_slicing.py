"""Unit tests for slice-based batch STT (change harden-batch-pipeline, task 6.1).

faster-whisper's whole-file VAD path normalizes log-mel features against the global
max of the concatenated speech array, silently dropping quiet content on long dynamic
recordings (see openspec/changes/harden-batch-pipeline/stt-preamble-loss-diagnosis.md).
SpeechToTextEngine.transcribe now slices the audio at VAD silence gaps so every
transcribe call normalizes locally.
"""

import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from voice_knowledge_lab import stt as stt_module
from voice_knowledge_lab.pipeline import load_config
from voice_knowledge_lab.stt import SpeechToTextEngine

SR = 16000


class FakeSegment:
    """Pretend whisper segment with slice-local start/end offsets."""

    def __init__(self, text: str, start: float = 0.0, end: float | None = None, words=None):
        self.text = text
        self.start = start
        self.end = start if end is None else end
        self.words = words


class FakeInfo:
    language = "en"
    language_probability = 0.75


class FakeModel:
    """Records every transcribe call; returns preset segment texts per call."""

    def __init__(self, outputs_per_call):
        self.outputs_per_call = outputs_per_call
        self.calls = []  # list of (audio_array, kwargs)

    def transcribe(self, audio, language=None, vad_filter=False, word_timestamps=False):
        self.calls.append((audio, {"language": language, "vad_filter": vad_filter}))
        index = min(len(self.calls) - 1, len(self.outputs_per_call) - 1)
        return iter([FakeSegment(t) for t in self.outputs_per_call[index]]), FakeInfo()


def region(start_s: float, end_s: float) -> dict:
    return {"start": int(start_s * SR), "end": int(end_s * SR)}


def build_engine(outputs_per_call, duration_s, regions, slice_seconds=180.0):
    """Patch stt's faster-whisper dependencies; return (engine, fake_model)."""
    fake_model = FakeModel(outputs_per_call)
    audio = np.zeros(int(duration_s * SR), dtype=np.float32)
    patches = [
        mock.patch.object(stt_module, "WhisperModel", return_value=fake_model),
        mock.patch.object(stt_module, "decode_audio", return_value=audio),
        mock.patch.object(stt_module, "get_speech_timestamps", return_value=regions),
    ]
    for p in patches:
        p.start()
    engine = SpeechToTextEngine(
        model_size="fake", device="cpu", compute_type="int8",
        slice_seconds=slice_seconds,
    )
    return engine, fake_model, patches


class TestShortFile(unittest.TestCase):
    """Files shorter than one slice behave exactly as before: a single call."""

    def test_single_call_whole_array(self):
        engine, fake, patches = build_engine([["alpha beta"]], duration_s=100, regions=[])
        try:
            result = engine.transcribe("fake.wav")
        finally:
            for p in patches:
                p.stop()
        self.assertEqual(len(fake.calls), 1)
        self.assertEqual(len(fake.calls[0][0]), 100 * SR)  # whole array
        self.assertEqual(fake.calls[0][1], {"language": None, "vad_filter": True})
        self.assertEqual([s.text for s in result.segments], ["alpha beta"])
        self.assertEqual(result.metadata["detected_language"], "en")
        self.assertEqual(result.metadata["language_probability"], 0.75)


class TestSlicing(unittest.TestCase):
    def test_long_file_cut_at_silence_gaps(self):
        # 600s file, 180s slices -> targets at 180s, 360s, 540s; VAD gaps centered
        # exactly on the first two (179-181s and 359-361s), none near 540s.
        regions = [region(0, 179), region(181, 359), region(361, 600)]
        engine, fake, patches = build_engine(
            [["alpha"], ["beta"], ["gamma"], ["delta"]],
            duration_s=600,
            regions=regions,
        )
        try:
            result = engine.transcribe("fake.wav")
        finally:
            for p in patches:
                p.stop()
        self.assertEqual(len(fake.calls), 4)
        lengths = [len(call[0]) for call in fake.calls]
        self.assertEqual(lengths, [180 * SR, 180 * SR, 180 * SR, 60 * SR])
        self.assertEqual(
            [s.text for s in result.segments], ["alpha", "beta", "gamma", "delta"]
        )

    def test_fallback_cut_when_no_silence_nearby(self):
        # One continuous region: no gaps -> cuts fall back to the exact targets.
        regions = [region(0, 600)]
        engine, fake, patches = build_engine(
            [["a"], ["b"], ["c"]], duration_s=600, regions=regions
        )
        try:
            engine.transcribe("fake.wav")
        finally:
            for p in patches:
                p.stop()
        lengths = [len(call[0]) for call in fake.calls]
        self.assertEqual(lengths, [180 * SR, 180 * SR, 180 * SR, 60 * SR])

    def test_gap_far_from_target_does_not_snap(self):
        # Gap midpoint at 250s is 70s from the 180s target (> 8s window): the cut
        # must stay at the exact target, giving a 250s first slice.
        regions = [region(0, 249), region(251, 600)]
        engine, fake, patches = build_engine(
            [["a"], ["b"]], duration_s=600, regions=regions
        )
        try:
            engine.transcribe("fake.wav")
        finally:
            for p in patches:
                p.stop()
        lengths = [len(call[0]) for call in fake.calls]
        # targets 180s, 360s, 540s: no gap nearby any of them -> exact cuts
        self.assertEqual(lengths, [180 * SR, 180 * SR, 180 * SR, 60 * SR])


class TestEdgeCases(unittest.TestCase):
    def test_empty_audio(self):
        engine, fake, patches = build_engine([["ignored"]], duration_s=0, regions=[])
        try:
            result = engine.transcribe("fake.wav")
        finally:
            for p in patches:
                p.stop()
        self.assertEqual(result.segments, [])
        self.assertEqual(len(fake.calls), 0)
        self.assertIsNone(result.metadata["detected_language"])

    def test_language_passthrough(self):
        engine, fake, patches = build_engine([["a"], ["b"], ["c"]], 600, [region(0, 600)])
        try:
            engine.transcribe("fake.wav", language="it")
        finally:
            for p in patches:
                p.stop()
        for _, kwargs in fake.calls:
            self.assertEqual(kwargs["language"], "it")
            self.assertTrue(kwargs["vad_filter"])

    def test_empty_segment_texts_skipped(self):
        engine, fake, patches = build_engine(
            [["  ", "keep me", "also "]], duration_s=100, regions=[]
        )
        try:
            result = engine.transcribe("fake.wav")
        finally:
            for p in patches:
                p.stop()
        self.assertEqual([s.text for s in result.segments], ["keep me", "also"])


class TestAbsoluteOffsets(unittest.TestCase):
    """Task 3.1: every returned segment carries absolute source offsets."""

    def test_segments_spanning_two_slices_get_absolute_offsets(self):
        # 600s file, exact 180s cuts (no VAD gaps). Slice 2 starts at 180s;
        # its segment's slice-local times are 5.0-9.0s -> absolute 185.0-189.0.
        regions = [region(0, 600)]
        outputs = [
            [("first", 1.0, 3.0)],
            [("second", 5.0, 9.0)],
            [("third", 0.0, 2.0)],
            [("   ", 0.0, 1.0)],  # 4th slice (540-600s): empty text, skipped
        ]
        class TimedFakeModel:
            def __init__(self):
                self.calls = []

            def transcribe(self, audio, language=None, vad_filter=False, word_timestamps=False):
                self.calls.append(audio)
                index = min(len(self.calls) - 1, len(outputs) - 1)
                segments = [
                    FakeSegment(text, start, end) for text, start, end in outputs[index]
                ]
                return iter(segments), FakeInfo()

        fake_model = TimedFakeModel()
        audio = np.zeros(600 * SR, dtype=np.float32)
        patches = [
            mock.patch.object(stt_module, "WhisperModel", return_value=fake_model),
            mock.patch.object(stt_module, "decode_audio", return_value=audio),
            mock.patch.object(stt_module, "get_speech_timestamps", return_value=regions),
        ]
        for p in patches:
            p.start()
        engine = SpeechToTextEngine(
            model_size="fake", device="cpu", compute_type="int8", slice_seconds=180.0
        )
        try:
            result = engine.transcribe("fake.wav")
        finally:
            for p in patches:
                p.stop()

        segments = result.segments
        self.assertEqual([s.text for s in segments], ["first", "second", "third"])
        self.assertAlmostEqual(segments[0].start_seconds, 1.0)
        self.assertAlmostEqual(segments[0].end_seconds, 3.0)
        # Slice 2 begins at sample 180*SR -> offset 180.0s applied.
        self.assertAlmostEqual(segments[1].start_seconds, 185.0)
        self.assertAlmostEqual(segments[1].end_seconds, 189.0)
        # Slice 3 begins at 360s.
        self.assertAlmostEqual(segments[2].start_seconds, 360.0)
        self.assertAlmostEqual(segments[2].end_seconds, 362.0)
        for segment in segments:
            self.assertGreaterEqual(segment.start_seconds, 0.0)
            self.assertGreater(segment.end_seconds, segment.start_seconds)


class TestWordTimestamps(unittest.TestCase):
    """Task 11.1: word timings survive on returned segments; word-less fakes work."""

    def test_word_timings_get_absolute_offsets(self):
        class FakeWord:
            def __init__(self, word, start, end):
                self.word = word
                self.start = start
                self.end = end

        class WordModel:
            def transcribe(self, audio, language=None, vad_filter=False, word_timestamps=False):
                seg = FakeSegment(
                    "ciao bello",
                    1.0,
                    3.0,
                    words=[FakeWord("ciao", 1.0, 1.8), FakeWord("bello", 2.0, 3.0)],
                )
                return iter([seg]), FakeInfo()

        audio = np.zeros(10 * SR, dtype=np.float32)
        patches = [
            mock.patch.object(stt_module, "WhisperModel", return_value=WordModel()),
            mock.patch.object(stt_module, "decode_audio", return_value=audio),
        ]
        for p in patches:
            p.start()
        engine = SpeechToTextEngine(model_size="fake", device="cpu", compute_type="int8")
        try:
            result = engine.transcribe("fake.wav")
        finally:
            for p in patches:
                p.stop()
        segment = result.segments[0]
        self.assertEqual([w.word for w in segment.words], ["ciao", "bello"])
        self.assertAlmostEqual(segment.words[0].start_seconds, 1.0)
        self.assertAlmostEqual(segment.words[1].end_seconds, 3.0)

    def test_segments_without_words_still_work(self):
        # FakeSegment.words defaults to None -> empty list on SttSegment.
        engine, fake, patches = build_engine([["plain"]], duration_s=100, regions=[])
        try:
            result = engine.transcribe("fake.wav")
        finally:
            for p in patches:
                p.stop()
        self.assertEqual(result.segments[0].words, [])
        self.assertEqual(result.segments[0].text, "plain")


class TestShippedConfig(unittest.TestCase):
    def test_shipped_config_has_slice_seconds(self):
        cfg = load_config(Path(__file__).resolve().parents[1] / "config" / "pipeline.yaml")
        self.assertEqual(cfg["stt"]["slice_seconds"], 180)


if __name__ == "__main__":
    unittest.main()
