"""Unit tests for the audio source layer (tasks 2.1-2.4)."""

import tempfile
import time
import unittest
from pathlib import Path

import wave

import numpy as np

from voice_knowledge_lab.audio_source import (
    AudioSource,
    AudioSourceError,
    FileReplaySource,
    NetworkStreamSource,
    build_source,
)


def make_tone_wav(path: Path, seconds: float, sample_rate: int = 16000, freq: float = 440.0) -> Path:
    """Generate a small mono PCM16 WAV file with a sine tone."""
    n = int(sample_rate * seconds)
    t = np.arange(n) / sample_rate
    samples = (np.sin(2 * np.pi * freq * t) * 0.3 * 32767).astype(np.int16)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        w.writeframes(samples.tobytes())
    return path


class StubSource(AudioSource):
    """Minimal stub used to verify the interface contract (task 2.1)."""

    sample_rate = 16000

    def open(self) -> None:
        self._opened = True

    def read_frames(self, num_frames: int) -> np.ndarray:
        return np.zeros(num_frames, dtype=np.float32)

    def close(self) -> None:
        self._closed = True


class TestAudioSourceInterface(unittest.TestCase):
    def test_stub_satisfies_interface(self):
        src = StubSource()
        self.assertIsInstance(src, AudioSource)
        with src as s:
            self.assertTrue(s._opened)
            frames = s.read_frames(160)
        self.assertTrue(s._closed)
        self.assertEqual(frames.shape, (160,))
        self.assertEqual(frames.dtype, np.float32)

    def test_incomplete_implementation_rejected(self):
        class Incomplete(AudioSource):
            pass

        with self.assertRaises(TypeError):
            Incomplete()


class TestFileReplaySource(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.wav = make_tone_wav(Path(self.tmp.name) / "tone.wav", seconds=0.3)

    def tearDown(self):
        self.tmp.cleanup()

    def test_emits_continuously_and_stops_at_eof(self):
        src = FileReplaySource(self.wav, sample_rate=16000, frame_duration_seconds=0.05, realtime=True)
        start = time.monotonic()
        chunks = []
        with src:
            while True:
                frames = src.read_frames(800)
                if frames.size == 0:
                    break
                self.assertEqual(frames.dtype, np.float32)
                self.assertGreater(len(frames), 0)
                chunks.append(frames)
        elapsed = time.monotonic() - start

        total = np.concatenate(chunks)
        expected = int(0.3 * 16000)
        self.assertAlmostEqual(len(total), expected, delta=160)
        # Real-time pacing: replaying 0.3 s of audio takes >= ~0.25 s.
        self.assertGreaterEqual(elapsed, 0.25)


class TestNetworkStreamSource(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.wav = make_tone_wav(Path(self.tmp.name) / "tone.wav", seconds=0.5)

    def tearDown(self):
        self.tmp.cleanup()

    def test_decodes_local_container_to_pcm(self):
        src = NetworkStreamSource(f"file://{self.wav}", sample_rate=16000, frame_duration_seconds=0.05)
        with src:
            frames = np.zeros(0, dtype=np.float32)
            while True:
                batch = src.read_frames(1600)
                if batch.size == 0:
                    break
                frames = np.concatenate([frames, batch])
        self.assertAlmostEqual(len(frames), int(0.5 * 16000), delta=1600)
        self.assertEqual(frames.dtype, np.float32)


class TestSourceFailureReporting(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def test_missing_file_raises(self):
        src = FileReplaySource(Path(self.tmp.name) / "nope.wav")
        with self.assertRaises(AudioSourceError):
            src.open()

    def test_missing_network_stream_raises(self):
        src = NetworkStreamSource("file:///nonexistent/stream.wav")
        with self.assertRaises(AudioSourceError):
            src.open()

    def test_corrupt_file_raises_not_silent(self):
        bad = Path(self.tmp.name) / "corrupt.wav"
        bad.write_bytes(b"this is not audio data" * 10)
        src = FileReplaySource(bad)
        with self.assertRaises(AudioSourceError):
            with src:
                src.read_frames(1600)

    def test_read_after_close_raises(self):
        wav = make_tone_wav(Path(self.tmp.name) / "tone.wav", seconds=0.1)
        src = FileReplaySource(wav, realtime=False)
        src.open()
        src.close()
        with self.assertRaises(AudioSourceError):
            src.read_frames(1600)


class TestBuildSource(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.wav = make_tone_wav(Path(self.tmp.name) / "tone.wav", seconds=0.1)

    def tearDown(self):
        self.tmp.cleanup()

    def test_selects_source_by_configuration(self):
        src = build_source({"type": "file_replay", "path": str(self.wav), "realtime": False})
        self.assertIsInstance(src, FileReplaySource)

        src = build_source({"type": "network_stream", "url": "file://x"})
        self.assertIsInstance(src, NetworkStreamSource)

        with self.assertRaises(AudioSourceError):
            build_source({"type": "microphone"})
        with self.assertRaises(AudioSourceError):
            build_source({"type": "file_replay"})  # missing path

    def test_file_replay_resamples_to_configured_rate(self):
        src = build_source(
            {"type": "file_replay", "path": str(self.wav), "sample_rate": 8000, "realtime": False}
        )
        with src:
            frames = np.zeros(0, dtype=np.float32)
            while True:
                batch = src.read_frames(800)
                if batch.size == 0:
                    break
                frames = np.concatenate([frames, batch])
        self.assertAlmostEqual(len(frames), int(0.1 * 8000), delta=800)


if __name__ == "__main__":
    unittest.main()

class TestDocumentedExample(unittest.TestCase):
    """Task 2.5: the docstring example must match the implemented interface."""

    def test_docstring_example_matches_interface(self):
        import re
        import textwrap

        import voice_knowledge_lab.audio_source as mod

        match = re.search(r"\.\. code-block:: python\n\n((?:(?:    .*)?\n)+)", mod.__doc__)
        self.assertIsNotNone(match, "documented example not found in module docstring")
        code = textwrap.dedent(match.group(1))
        namespace: dict = {}
        exec(compile(code, "<docstring example>", "exec"), namespace)
        example_class = namespace["SilentSource"]
        self.assertTrue(issubclass(example_class, AudioSource))
        instance = example_class()
        with instance as src:
            frames = src.read_frames(100)
        self.assertEqual(frames.shape, (100,))
        self.assertEqual(frames.dtype, np.float32)


if __name__ == "__main__":
    unittest.main()
