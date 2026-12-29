"""Triage integration tests: triage.json persistence and CLI tag output.

Change generalized-text-input, tasks 1.3/2.4. The whisper model, audio
decoding, and LLM are faked like in the smoke test, so no real models or
network are touched. triage.json must exist for both kinds, and text runs
must complete end to end through the shared cleaning/summarization tail.
"""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

import numpy as np
import yaml

from voice_knowledge_lab import cli
from voice_knowledge_lab import stt as stt_module
from voice_knowledge_lab.schemas import StepResult

MINIMAL_CONFIG = {
    "stt": {"model_size": "tiny", "device": "cpu", "compute_type": "int8"},
    "llm": {
        "default_base_url": "http://x/v1",
        "steps": {"cleaner": {"model": "m"}, "summarizer": {"model": "m"}},
    },
    "output": {},
}


class FakeSegment:
    def __init__(self, text, start, end):
        self.text = text
        self.start = start
        self.end = end


class FakeInfo:
    language = "en"
    language_probability = 0.9


class FakeWhisperModel:
    def transcribe(self, audio, language=None, vad_filter=False, word_timestamps=False):
        return iter([FakeSegment("hello world", 0.5, 2.0)]), FakeInfo()


class FakeLLMClient:
    def __init__(self, **kwargs):
        self.kwargs = kwargs

    def chat(self, step_name, model, system_prompt, user_prompt, temperature=0.2):
        # Contains English stopwords so the summarizer's target-language
        # check passes (change fix-stt-empty-and-summary-language).
        return StepResult(
            step_name=step_name, content="the summary is ready", elapsed_seconds=0.01
        )


class TriageCliTest(unittest.TestCase):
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
                stt_module, "decode_audio", side_effect=lambda path, **kw: np.zeros(100, dtype=np.float32)
            ),
            mock.patch("voice_knowledge_lab.pipeline.LlamaServerClient", FakeLLMClient),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        code = 0
        with mock.patch("sys.argv", ["voice-knowledge-lab", "--config", str(self.config_path), *argv]):
            with redirect_stdout(out), redirect_stderr(err):
                try:
                    cli.main()
                except SystemExit as exc:
                    code = exc.code or 0
        return code, out.getvalue(), err.getvalue()

    def test_audio_run_persists_media_tags_and_cli_prints_them(self):
        wav = Path(self.tmp.name) / "sample.wav"
        wav.write_bytes(b"RIFFxxxxWAVEfake")
        code, out, _ = self.run_cli(str(wav))
        self.assertEqual(code, 0)
        self.assertIn("[triage] input:media source:file", out)
        runs = list((Path(self.tmp.name) / "runs").iterdir())
        self.assertEqual(len(runs), 1)
        triage = json.loads((runs[0] / "triage.json").read_text())
        self.assertEqual(triage, {"kind": "media", "tags": ["input:media", "source:file"]})

    def test_text_run_completes_with_text_tags(self):
        srt = Path(self.tmp.name) / "sample.srt"
        srt.write_text(
            "1\n00:00:01,000 --> 00:00:02,000\n<v Alice>Hi</v>\n\n"
            "2\n00:00:02,500 --> 00:00:03,000\n<v Bob>Hello</v>\n",
            encoding="utf-8",
        )
        code, out, _ = self.run_cli(str(srt))
        self.assertEqual(code, 0)
        self.assertIn("[triage] input:text format:srt", out)
        runs = list((Path(self.tmp.name) / "runs").iterdir())
        self.assertEqual(len(runs), 1)
        run_dir = runs[0]
        triage = json.loads((run_dir / "triage.json").read_text())
        self.assertEqual(triage, {"kind": "text", "tags": ["input:text", "format:srt"]})
        # Full artifact set: raw turns (no timings), cleaned turns, summary.
        names = sorted(p.name for p in run_dir.iterdir())
        self.assertIn("01_raw_turns.jsonl", names)
        self.assertIn("02_cleaned_turns.json", names)
        self.assertIn("03_summary.md", names)
        self.assertNotIn("diarization.json", names)
        raw = [json.loads(line) for line in (run_dir / "01_raw_turns.jsonl").read_text().splitlines()]
        self.assertEqual([t["speaker"] for t in raw], ["Alice", "Bob"])
        self.assertTrue(all(t["start_seconds"] is None for t in raw))


if __name__ == "__main__":
    unittest.main()
