"""End-to-end smoke test for the batch pipeline with faked models.

Change add-speaker-turns-to-batch-pipeline, task 3.2: after ``stt.py`` started
returning timed segments (``BatchSttResult``) instead of a joined string, the
batch path must still run end to end (task 8.1: now on the turn-grained
artifact set). The whisper model and the LLM server are faked; audio decoding
and VAD are faked too, so no real models or network are touched.
"""

import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

import numpy as np
import yaml

from voice_knowledge_lab import pipeline as pipeline_module
from voice_knowledge_lab import stt as stt_module
from voice_knowledge_lab.pipeline import _new_run_dir, run_first_three_steps
from voice_knowledge_lab.schemas import BatchSttResult, PipelineStepError, StepResult

SR = 16000

MINIMAL_CONFIG = {
    "stt": {"model_size": "tiny", "device": "cpu", "compute_type": "int8"},
    "llm": {
        "default_base_url": "http://x/v1",
        "steps": {"cleaner": {"model": "m"}, "summarizer": {"model": "m"}},
    },
    "output": {},
}


class FakeSegment:
    def __init__(self, text: str, start: float, end: float):
        self.text = text
        self.start = start
        self.end = end


class FakeInfo:
    language = "en"
    language_probability = 0.9


class FakeWhisperModel:
    """Returns two timed segments for the whole (short) file."""

    def transcribe(self, audio, language=None, vad_filter=False, word_timestamps=False):
        segments = [
            FakeSegment("hello world", 0.5, 2.0),
            # Gap > the 2.0s turn tolerance: this becomes its own turn.
            FakeSegment("second utterance", 10.0, 12.5),
        ]
        return iter(segments), FakeInfo()


class FakeLLMClient:
    """Stands in for LlamaServerClient: every chat call echoes cleaned text."""

    def __init__(self, **kwargs):
        self.kwargs = kwargs

    def chat(self, step_name, model, system_prompt, user_prompt, temperature=0.2):
        return StepResult(
            step_name=step_name,
            # Contains English stopwords so the summarizer's target-language
            # check passes (change fix-stt-empty-and-summary-language).
            content=f"[{step_name}] the summary is ready: {user_prompt.strip().splitlines()[-1]}",
            elapsed_seconds=0.01,
        )


class PipelineSmokeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.runs_dir = Path(self.tmp.name) / "runs"
        cfg = dict(MINIMAL_CONFIG)
        cfg["output"] = {"runs_dir": str(self.runs_dir)}
        self.config_path = Path(self.tmp.name) / "pipeline.yaml"
        self.config_path.write_text(yaml.safe_dump(cfg), encoding="utf-8")

        self.audio = np.zeros(10 * SR, dtype=np.float32)
        patches = [
            mock.patch.object(stt_module, "WhisperModel", return_value=FakeWhisperModel()),
            mock.patch.object(stt_module, "decode_audio", return_value=self.audio),
            mock.patch(
                "voice_knowledge_lab.pipeline.LlamaServerClient", FakeLLMClient
            ),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def test_batch_path_runs_end_to_end(self):
        result, run_dir = run_first_three_steps(
            audio_path="fake.wav", config_path=str(self.config_path)
        )

        # The turn-grained artifact set (01_raw_transcript.txt and
        # 02_cleaned_text.txt are gone); triage.json is always written
        # (generalized-text-input).
        names = sorted(p.name for p in run_dir.iterdir())
        self.assertEqual(
            names,
            [
                "01_raw_turns.jsonl",
                "02_cleaned_turns.json",
                "03_summary.md",
                "diarization.json",
                "run_summary.json",
                "triage.json",
            ],
        )
        # The STT segments became timed turns.
        lines = (run_dir / "01_raw_turns.jsonl").read_text().strip().splitlines()
        raw_turns = [json.loads(line) for line in lines]
        self.assertEqual([t["text"] for t in raw_turns], ["hello world", "second utterance"])
        self.assertEqual(
            [(t["start_seconds"], t["end_seconds"]) for t in raw_turns],
            [(0.5, 2.0), (10.0, 12.5)],
        )
        self.assertEqual({t["speaker"] for t in raw_turns}, {"SPEAKER_0"})
        # The cleaned list has the same turn count with attribution intact.
        cleaned = json.loads((run_dir / "02_cleaned_turns.json").read_text())
        self.assertEqual(len(cleaned), len(raw_turns))
        for raw, clean in zip(raw_turns, cleaned):
            self.assertEqual(clean["speaker"], raw["speaker"])
            self.assertEqual(clean["start_seconds"], raw["start_seconds"])
        self.assertTrue(result.summary)
        self.assertEqual(
            sorted(result.timings_seconds), ["cleaner", "stt", "summarizer"]
        )
        self.assertEqual(result.speaker_attribution.detection_status, "disabled")
        # The run directory carries the mode suffix and run_summary.json
        # records the mode (change rationalize-modes-and-target-language).
        self.assertTrue(run_dir.name.endswith("_batch"))
        summary = json.loads((run_dir / "run_summary.json").read_text())
        self.assertEqual(summary["mode"], "batch")
        # The transcription language is recorded (auto-detected here: "en").
        self.assertEqual(summary["stt_language"], "en")


class EmptySttFailureTest(unittest.TestCase):
    """Zero transcript segments fail the run at the STT step
    (change fix-stt-empty-and-summary-language)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        runs_dir = Path(self.tmp.name) / "runs"
        cfg = dict(MINIMAL_CONFIG)
        cfg["output"] = {"runs_dir": str(runs_dir)}
        self.config_path = Path(self.tmp.name) / "pipeline.yaml"
        self.config_path.write_text(yaml.safe_dump(cfg), encoding="utf-8")

        class _EmptyEngine:
            name = "tinyasr"

            def transcribe(self, audio_path, language=None):
                return BatchSttResult(
                    segments=[],
                    elapsed_seconds=0.01,
                    metadata={"language_used": "it", "detected_language": "it"},
                )

        patches = [
            mock.patch.object(
                stt_module, "decode_audio", return_value=np.zeros(10 * SR, dtype=np.float32)
            ),
            mock.patch(
                "voice_knowledge_lab.pipeline.build_stt_engine",
                return_value=_EmptyEngine(),
            ),
            mock.patch("voice_knowledge_lab.pipeline.LlamaServerClient", FakeLLMClient),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def test_zero_segments_fail_the_run_with_engine_and_language(self):
        with self.assertRaises(PipelineStepError) as ctx:
            run_first_three_steps(
                audio_path="fake.wav", config_path=str(self.config_path)
            )
        err = ctx.exception
        self.assertEqual(err.step_name, "stt")
        self.assertEqual(err.details, {"engine": "tinyasr", "language": "it"})
        # The error names the step, the engine, and the language used.
        message = str(err)
        self.assertIn("stt", message)
        self.assertIn("tinyasr", message)
        self.assertIn("it", message)

        run_dir = err.run_dir
        # No summary artifact is produced on the failure path.
        self.assertFalse((run_dir / "03_summary.md").exists())
        self.assertFalse((run_dir / "01_raw_turns.jsonl").exists())
        # The partial run summary records the language and engine.
        summary = json.loads((run_dir / "run_summary.json").read_text())
        self.assertIsNone(summary["summary"])
        self.assertEqual(summary["stt_engine"], "tinyasr")
        self.assertEqual(summary["stt_language"], "it")


class RunDirNamingTest(unittest.TestCase):
    """Task 2.1: run directory names carry the mode suffix; collisions keep it."""

    def test_run_dir_name_carries_batch_suffix(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = _new_run_dir(Path(tmp))
            self.assertTrue(run_dir.name.endswith("_batch"))
            self.assertTrue(run_dir.is_dir())

    def test_collision_suffix_preserves_mode_suffix(self):
        class FrozenDateTime:
            @staticmethod
            def now():
                return datetime(2025, 1, 1, 0, 0, 0)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with mock.patch("voice_knowledge_lab.pipeline.datetime", FrozenDateTime):
                first = _new_run_dir(root)
                second = _new_run_dir(root)
            self.assertEqual(first.name, "20250101_000000_batch")
            self.assertEqual(second.name, "20250101_000000_batch_1")


class TargetLanguagePipelineTest(unittest.TestCase):
    """Task 3.1: target_language threads from the caller into the
    summarizer construction (CLI passes it through unchanged)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        runs_dir = Path(self.tmp.name) / "runs"
        cfg = dict(MINIMAL_CONFIG)
        cfg["output"] = {"runs_dir": str(runs_dir)}
        self.config_path = Path(self.tmp.name) / "pipeline.yaml"
        self.config_path.write_text(yaml.safe_dump(cfg), encoding="utf-8")
        patches = [
            mock.patch.object(stt_module, "WhisperModel", return_value=FakeWhisperModel()),
            mock.patch.object(
                stt_module, "decode_audio", return_value=np.zeros(10 * SR, dtype=np.float32)
            ),
            mock.patch("voice_knowledge_lab.pipeline.LlamaServerClient", FakeLLMClient),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def _recorder(self):
        recorded = {}

        class RecordingSummarizer:
            def __init__(self, **kwargs):
                recorded.update(kwargs)

            def summarize(self, text):
                return StepResult(
                    step_name="summarizer", content="# ok", elapsed_seconds=0.1
                )

        return RecordingSummarizer, recorded

    def test_target_language_passed_to_summarizer(self):
        cls, recorded = self._recorder()
        with mock.patch.object(pipeline_module, "TextSummarizer", cls):
            run_first_three_steps(
                audio_path="fake.wav",
                config_path=str(self.config_path),
                target_language="it",
            )
        self.assertEqual(recorded["target_language"], "it")

    def test_target_language_absent_passes_none(self):
        cls, recorded = self._recorder()
        with mock.patch.object(pipeline_module, "TextSummarizer", cls):
            run_first_three_steps(audio_path="fake.wav", config_path=str(self.config_path))
        self.assertIsNone(recorded["target_language"])


if __name__ == "__main__":
    unittest.main()