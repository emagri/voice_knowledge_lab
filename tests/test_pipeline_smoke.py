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
from pathlib import Path
from unittest import mock

import numpy as np
import yaml

from voice_knowledge_lab import stt as stt_module
from voice_knowledge_lab.pipeline import run_first_three_steps
from voice_knowledge_lab.schemas import StepResult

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
            content=f"[{step_name}] {user_prompt.strip().splitlines()[-1]}",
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


if __name__ == "__main__":
    unittest.main()