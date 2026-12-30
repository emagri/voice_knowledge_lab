"""Integration tests for incremental persistence and failure reporting in
the batch pipeline (change harden-batch-pipeline, tasks 3.1-3.3, 4.1;
moved to the turn-grained artifact set by add-speaker-turns-to-batch-pipeline,
task 8.1)."""

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest import mock

import yaml

from voice_knowledge_lab import cli
from voice_knowledge_lab.pipeline import load_config, run_first_three_steps
from voice_knowledge_lab.schemas import (
    BatchCleanResult,
    BatchSttResult,
    PipelineStepError,
    SttSegment,
    StepResult,
    Turn,
)

MINIMAL_CONFIG = {
    "stt": {"model_size": "tiny", "device": "cpu", "compute_type": "int8"},
    "llm": {
        "default_base_url": "http://x/v1",
        "steps": {"cleaner": {"model": "m"}, "summarizer": {"model": "m"}},
    },
    "output": {},
}


class StubSTTEngine:
    """Replaces the STT engine: no model loading."""

    name = "stub"

    def __init__(self, model_size, device, compute_type, slice_seconds=180.0):
        pass

    def transcribe(self, audio_path, language=None):
        return BatchSttResult(
            segments=[
                SttSegment(start_seconds=0.0, end_seconds=1.0, text="raw transcript")
            ],
            elapsed_seconds=0.1,
        )


def _stt_engine_factory(stt_stub):
    """Factory standing in for pipeline.build_stt_engine (stub engine)."""

    def factory(stt_cfg):
        return stt_stub(model_size="tiny", device="cpu", compute_type="int8")

    return factory


class StubCleaner:
    def __init__(self, **kwargs):
        self.kwargs = kwargs

    def clean_turns(self, turns, on_chunk=None):
        cleaned = [
            turn.model_copy(update={"text": "cleaned " + turn.text}) for turn in turns
        ]
        if on_chunk is not None:
            on_chunk(list(cleaned))
        return BatchCleanResult(turns=cleaned, elapsed_seconds=0.1)


class FailingCleaner:
    def __init__(self, **kwargs):
        pass

    def clean_turns(self, turns, on_chunk=None):
        exc = RuntimeError("timeout")
        exc.chunk_index = 2
        raise exc


class StubSummarizer:
    def __init__(self, **kwargs):
        pass

    def summarize(self, text):
        return StepResult(step_name="summarizer", content="# Summary\nok", elapsed_seconds=0.1)


class IncrementalPersistenceTestBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.runs_dir = Path(self.tmp.name) / "runs"
        cfg = dict(MINIMAL_CONFIG)
        cfg["output"] = {"runs_dir": str(self.runs_dir)}
        self.config_path = Path(self.tmp.name) / "pipeline.yaml"
        self.config_path.write_text(yaml.safe_dump(cfg), encoding="utf-8")
        # The pipeline copies local media inputs into the run directory
        # (change add-frontend-launch-status-ux): the fake input must exist.
        self.input_path = Path(self.tmp.name) / "fake.wav"
        self.input_path.write_bytes(b"RIFFfake")

    def run_pipeline(self, **stubs):
        with mock.patch.multiple(
            "voice_knowledge_lab.pipeline",
            build_stt_engine=_stt_engine_factory(stubs.get("stt", StubSTTEngine)),
            TranscriptCleaner=stubs.get("cleaner", StubCleaner),
            TextSummarizer=stubs.get("summarizer", StubSummarizer),
            create=True,
        ):
            return run_first_three_steps(
                audio_path=str(self.input_path), config_path=str(self.config_path)
            )


class TestIncrementalPersistence(IncrementalPersistenceTestBase):
    """Task 3.1: artifacts written as steps complete."""

    def test_success_writes_all_artifacts(self):
        _, run_dir = self.run_pipeline()
        names = sorted(p.name for p in run_dir.iterdir())
        self.assertEqual(
            names,
            [
                "00_audio.wav",
                "01_raw_turns.jsonl",
                "02_cleaned_turns.json",
                "03_summary.md",
                "diarization.json",
                "progress.json",
                "run_summary.json",
                "triage.json",
            ],
        )
        # 01 is JSONL: one turn per line, as produced.
        lines = (run_dir / "01_raw_turns.jsonl").read_text().strip().splitlines()
        turns = [json.loads(line) for line in lines]
        self.assertEqual(len(turns), 1)
        self.assertEqual(turns[0]["text"], "raw transcript")
        self.assertEqual(turns[0]["speaker"], "SPEAKER_0")  # detection disabled
        # 02 is a JSON array of cleaned turns.
        cleaned = json.loads((run_dir / "02_cleaned_turns.json").read_text())
        self.assertEqual(cleaned[0]["text"], "cleaned raw transcript")
        # diarization.json exists even when detection is disabled.
        diarization = json.loads((run_dir / "diarization.json").read_text())
        self.assertFalse(diarization["enabled"])
        self.assertEqual(diarization["spans"], [])

    def test_failure_keeps_completed_artifacts(self):
        with self.assertRaises(PipelineStepError) as ctx:
            self.run_pipeline(cleaner=FailingCleaner)
        exc = ctx.exception
        self.assertEqual(exc.step_name, "cleaner")
        self.assertEqual(exc.chunk_index, 2)
        self.assertIsNotNone(exc.run_dir)
        self.assertTrue(exc.run_dir.exists())
        names = sorted(p.name for p in exc.run_dir.iterdir())
        # Raw turns (and the always-written diarization/triage records) survive.
        self.assertEqual(
            names,
            [
                "00_audio.wav",
                "01_raw_turns.jsonl",
                "diarization.json",
                "progress.json",
                "triage.json",
            ],
        )


class TestStepErrorAnnotation(IncrementalPersistenceTestBase):
    """Task 3.2: PipelineStepError fields for mid-chunk cleaning failure."""

    def test_fields(self):
        with self.assertRaises(PipelineStepError) as ctx:
            self.run_pipeline(cleaner=FailingCleaner)
        exc = ctx.exception
        self.assertIsInstance(exc.cause, RuntimeError)
        self.assertEqual(str(exc.step_name), "cleaner")
        self.assertIn("chunk 2", str(exc))
        self.assertIn("timeout", str(exc))


class TestCliFailureReporting(IncrementalPersistenceTestBase):
    """Task 3.3: CLI prints step/chunk and partial-artifact location, exits non-zero."""

    def test_cli_reports_and_exits_nonzero(self):
        err = io.StringIO()

        def boom(**kwargs):
            raise PipelineStepError(
                "cleaner", run_dir="/tmp/whatever/run", chunk_index=3, cause=RuntimeError("boom")
            )

        with mock.patch.object(cli, "run_first_three_steps", boom):
            with mock.patch.object(sys, "argv", ["voice-knowledge-lab", "fake.wav"]):
                with redirect_stderr(err):
                    with self.assertRaises(SystemExit) as ctx:
                        cli.main()
        self.assertEqual(ctx.exception.code, 1)
        output = err.getvalue()
        self.assertIn("step 'cleaner'", output)
        self.assertIn("chunk 3", output)
        self.assertIn("/tmp/whatever/run", output)


class TestConfigDefaults(unittest.TestCase):
    """Task 4.1: the shipped config parses and exposes the new keys."""

    def test_shipped_config_has_new_keys(self):
        cfg = load_config(Path(__file__).resolve().parents[1] / "config" / "pipeline.yaml")
        llm = cfg["llm"]
        self.assertEqual(llm["max_tokens_cap"], 4096)
        self.assertEqual(llm["timeout_seconds"], 600.0)
        self.assertEqual(llm["chunking"]["max_chunk_tokens"], 2000)
        self.assertEqual(llm["chunking"]["context_window_sentences"], 3)
        for step in ("cleaner", "summarizer"):
            self.assertFalse(llm["steps"][step]["enable_thinking"])


if __name__ == "__main__":
    unittest.main()
