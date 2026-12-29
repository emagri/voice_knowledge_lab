"""Unit tests for the optional diarizer wrapper (diarizer.py).

Change add-speaker-turns-to-batch-pipeline, task 5.1: the module must import
and the batch path must run with torch/pyannote unavailable (lazy import),
and a successful fake run must convert pyannote turns into SpeakerSpans.
"""

import os
import subprocess
import sys
import unittest
from unittest import mock

from voice_knowledge_lab.diarizer import (
    DEFAULT_DIARIZATION_MODEL,
    DiarizationUnavailableError,
    run_diarization,
)


class TestLazyImport(unittest.TestCase):
    """Task 5.1: no torch at import time; unavailable torch degrades."""

    def test_module_imports_with_torch_blocked(self):
        # Simulate a machine without the extra: any `import torch` raises.
        # Run in a subprocess so the blocked-torch state cannot leak into
        # other tests via module reloading.
        src = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src")
        code = (
            "import sys; sys.modules['torch'] = None; "
            "import voice_knowledge_lab.diarizer as d; "
            "assert hasattr(d, 'run_diarization')"
        )
        result = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
            env={**os.environ, "PYTHONPATH": src},
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_run_diarization_raises_unavailable_without_torch(self):
        with mock.patch.dict(sys.modules, {"torch": None}):
            with self.assertRaises(DiarizationUnavailableError) as ctx:
                run_diarization("fake.wav")
        self.assertIn("unavailable", ctx.exception.reason)

    def test_unavailable_carries_reason(self):
        exc = DiarizationUnavailableError("missing HF token")
        self.assertEqual(exc.reason, "missing HF token")
        self.assertIn("missing HF token", str(exc))


class _FakeTurn:
    def __init__(self, start: float, end: float):
        self.start = start
        self.end = end


class _FakeAnnotation:
    def __init__(self, rows):
        self.rows = rows  # list of (start, end, label)

    def itertracks(self, yield_label=False):
        for start, end, label in self.rows:
            yield _FakeTurn(start, end), None, label


class _FakeOutput:
    def __init__(self, rows):
        self.speaker_diarization = _FakeAnnotation(rows)


class _FakePipeline:
    rows = [(0.0, 5.0, "SPEAKER_A"), (6.0, 9.0, "SPEAKER_B")]
    calls = []

    @classmethod
    def from_pretrained(cls, model_id, token=None):
        cls.calls.append(("load", model_id, token))
        return cls()

    def __call__(self, payload):
        _FakePipeline.calls.append(("run", payload["sample_rate"]))
        return _FakeOutput(self.rows)


class _FakeTensor:
    def unsqueeze(self, dim):
        return self


class TestFakeDiarizationRun(unittest.TestCase):
    """The span conversion works with faked modules (no model, no torch)."""

    def setUp(self):
        _FakePipeline.calls = []
        import types

        import numpy as np

        self.audio = np.zeros(16000, dtype=np.float32)

        # Fake torch/pyannote via sys.modules so this test also passes on a
        # machine without the diarization extra installed (task 10.2).
        fake_torch = types.ModuleType("torch")
        fake_torch.from_numpy = lambda arr: _FakeTensor()
        fake_pyannote = types.ModuleType("pyannote")
        fake_audio = types.ModuleType("pyannote.audio")
        fake_audio.Pipeline = _FakePipeline
        fake_pyannote.audio = fake_audio

        patches = [
            mock.patch("voice_knowledge_lab.audio_io.decode_audio", return_value=self.audio),
            mock.patch.dict(
                sys.modules,
                {"torch": fake_torch, "pyannote": fake_pyannote, "pyannote.audio": fake_audio},
            ),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def test_spans_from_fake_pipeline(self):
        spans = run_diarization("fake.wav")
        self.assertEqual(len(spans), 2)
        self.assertEqual(spans[0].label, "SPEAKER_A")
        self.assertAlmostEqual(spans[0].start_seconds, 0.0)
        self.assertAlmostEqual(spans[0].end_seconds, 5.0)
        self.assertEqual(spans[1].label, "SPEAKER_B")
        self.assertAlmostEqual(spans[1].start_seconds, 6.0)

    def test_model_and_token_passed_through(self):
        run_diarization("fake.wav", model_id="some/model", token="hf_test")
        self.assertEqual(
            _FakePipeline.calls[0], ("load", "some/model", "hf_test")
        )
        self.assertEqual(DEFAULT_DIARIZATION_MODEL, "pyannote/speaker-diarization-community-1")

    def test_pipeline_error_degrades_to_unavailable(self):
        with mock.patch.object(_FakePipeline, "__call__", side_effect=RuntimeError("boom")):
            with self.assertRaises(DiarizationUnavailableError) as ctx:
                run_diarization("fake.wav")
        self.assertIn("boom", ctx.exception.reason)


if __name__ == "__main__":
    unittest.main()