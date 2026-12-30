"""Integration tests for diarization, attribution and incremental persistence
in the turn-grained batch pipeline.

Change add-speaker-turns-to-batch-pipeline, tasks 5.2, 5.3, 6.3, 8.1, 8.2.
All models are faked: no torch, no whisper, no LLM server.
"""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

from voice_knowledge_lab.diarizer import DiarizationUnavailableError
from voice_knowledge_lab.pipeline import run_first_three_steps
from voice_knowledge_lab.schemas import (
    BatchCleanResult,
    BatchSttResult,
    SpeakerSpan,
    SttSegment,
    StepResult,
    Turn,
    WordTiming,
)

MINIMAL_CONFIG = {
    "stt": {"model_size": "tiny", "device": "cpu", "compute_type": "int8"},
    "llm": {
        "default_base_url": "http://x/v1",
        "steps": {"cleaner": {"model": "m"}, "summarizer": {"model": "m"}},
    },
    "output": {},
    "diarization": {"enabled": False},
}

FAKE_SPANS = [
    SpeakerSpan(start_seconds=0.0, end_seconds=5.0, label="SPEAKER_A"),
    SpeakerSpan(start_seconds=10.0, end_seconds=15.0, label="SPEAKER_B"),
]

# Segments: two speakers, each with a gap > tolerance -> one turn per segment.
FAKE_SEGMENTS = [
    SttSegment(start_seconds=0.5, end_seconds=4.0, text="first voice"),
    SttSegment(start_seconds=10.5, end_seconds=14.0, text="second voice"),
]


class StubSTTEngine:
    name = "stub"

    def __init__(self, model_size, device, compute_type, slice_seconds=180.0):
        pass

    def transcribe(self, audio_path, language=None):
        return BatchSttResult(segments=list(FAKE_SEGMENTS), elapsed_seconds=0.1)


def _stt_engine_factory(stt_stub):
    """Factory standing in for pipeline.build_stt_engine (stub engine)."""

    def factory(stt_cfg):
        return stt_stub(model_size="tiny", device="cpu", compute_type="int8")

    return factory


class StubCleaner:
    """Cleans every turn by uppercasing; snapshots the run dir at construction."""

    snapshots = []

    def __init__(self, **kwargs):
        pass

    def clean_turns(self, turns, on_chunk=None):
        StubCleaner.snapshots.append(list(turns))
        cleaned = [
            turn.model_copy(update={"text": turn.text.upper()}) for turn in turns
        ]
        if on_chunk is not None:
            on_chunk(list(cleaned))
        return BatchCleanResult(turns=cleaned, elapsed_seconds=0.1)


class StubSummarizer:
    def __init__(self, **kwargs):
        pass

    def summarize(self, text):
        return StepResult(step_name="summarizer", content="# Summary\nok", elapsed_seconds=0.1)


class FailingSummarizer:
    def __init__(self, **kwargs):
        pass

    def summarize(self, text):
        raise RuntimeError("llm down")


class PipelineDiarizationTestBase(unittest.TestCase):
    def setUp(self):
        StubCleaner.snapshots = []
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.runs_dir = Path(self.tmp.name) / "runs"
        cfg = yaml.safe_load(yaml.safe_dump(MINIMAL_CONFIG))
        cfg["output"] = {"runs_dir": str(self.runs_dir)}
        self.cfg = cfg
        self.config_path = Path(self.tmp.name) / "pipeline.yaml"
        self._write_config()
        # The pipeline copies local media inputs into the run directory
        # (change add-frontend-launch-status-ux): the fake input must exist.
        self.input_path = Path(self.tmp.name) / "fake.wav"
        self.input_path.write_bytes(b"RIFFfake")

    def _write_config(self):
        self.config_path.write_text(yaml.safe_dump(self.cfg), encoding="utf-8")

    def run_pipeline(self, roster_path=None, **stubs):
        with mock.patch.multiple(
            "voice_knowledge_lab.pipeline",
            build_stt_engine=_stt_engine_factory(stubs.get("stt", StubSTTEngine)),
            TranscriptCleaner=stubs.get("cleaner", StubCleaner),
            TextSummarizer=stubs.get("summarizer", StubSummarizer),
            create=True,
        ):
            return run_first_three_steps(
                audio_path=str(self.input_path),
                config_path=str(self.config_path),
                roster_path=roster_path,
            )

    def write_roster(self, names):
        path = Path(self.tmp.name) / "roster.json"
        path.write_text(json.dumps({"names": names}), encoding="utf-8")
        return path


class TestShippedConfigDefault(unittest.TestCase):
    """Change generalized-text-input, task 3.1: diarization is on by default.

    Runs without the optional dependency degrade via the existing
    TestDiarizationDegradation path; this only pins the shipped default.
    """

    def test_shipped_config_enables_diarization(self):
        config_path = Path(__file__).resolve().parents[1] / "config" / "pipeline.yaml"
        cfg = yaml.safe_load(config_path.read_text(encoding="utf-8"))
        self.assertTrue(cfg["diarization"]["enabled"])


class TestDiarizationDegradation(PipelineDiarizationTestBase):
    """Task 5.2: enabled-but-failed detection degrades, never aborts."""

    def setUp(self):
        super().setUp()
        self.cfg["diarization"] = {"enabled": True}
        self._write_config()

    def test_missing_token_completes_run_with_constant_label(self):
        with mock.patch(
            "voice_knowledge_lab.pipeline.run_diarization",
            side_effect=DiarizationUnavailableError("missing HF token"),
        ):
            result, run_dir = self.run_pipeline()

        # Full turn list, constant label on every turn.
        self.assertTrue(result.cleaned_turns)
        self.assertEqual({t.speaker for t in result.cleaned_turns}, {"SPEAKER_0"})
        self.assertEqual({t.speaker for t in result.raw_turns}, {"SPEAKER_0"})

        # Failure recorded in the run summary attribution.
        attribution = result.speaker_attribution
        self.assertEqual(attribution.detection_status, "unavailable")
        self.assertTrue(attribution.detection_enabled)
        self.assertIn("missing HF token", attribution.failure_reason)
        run_summary = json.loads((run_dir / "run_summary.json").read_text())
        self.assertEqual(
            run_summary["speaker_attribution"]["detection_status"], "unavailable"
        )

    def test_diarization_json_written_on_failure(self):
        with mock.patch(
            "voice_knowledge_lab.pipeline.run_diarization",
            side_effect=DiarizationUnavailableError("nope"),
        ):
            _, run_dir = self.run_pipeline()
        diarization = json.loads((run_dir / "diarization.json").read_text())
        self.assertTrue(diarization["enabled"])
        self.assertEqual(diarization["detection_status"], "unavailable")
        self.assertEqual(diarization["spans"], [])
        self.assertEqual(diarization["label_count"], 0)


class TestDiarizationSuccess(PipelineDiarizationTestBase):
    """Tasks 5.3 and 6.3: spans persisted, mapping recorded."""

    def setUp(self):
        super().setUp()
        self.cfg["diarization"] = {"enabled": True}
        self._write_config()

    def _fake_diarization(self):
        return mock.patch(
            "voice_knowledge_lab.pipeline.run_diarization", return_value=list(FAKE_SPANS)
        )

    def test_diarization_json_contains_fake_spans(self):
        # Task 5.3.
        with self._fake_diarization():
            _, run_dir = self.run_pipeline()
        diarization = json.loads((run_dir / "diarization.json").read_text())
        self.assertEqual(diarization["detection_status"], "ok")
        self.assertEqual(diarization["label_count"], 2)
        self.assertEqual(len(diarization["spans"]), 2)
        self.assertEqual(
            diarization["spans"][0],
            {"start_seconds": 0.0, "end_seconds": 5.0, "label": "SPEAKER_A"},
        )

    def test_spans_label_the_turns(self):
        with self._fake_diarization():
            result, _ = self.run_pipeline()
        speakers = [t.speaker for t in result.raw_turns]
        self.assertEqual(speakers, ["SPEAKER_A", "SPEAKER_B"])

    def test_roster_mapping_in_run_summary(self):
        # Task 6.3: mapping present and in first-appearance order.
        roster = self.write_roster(["Ana", "Bea"])
        with self._fake_diarization():
            result, run_dir = self.run_pipeline(roster_path=roster)
        attribution = result.speaker_attribution
        self.assertEqual(attribution.detection_status, "ok")
        self.assertEqual(
            attribution.label_to_name, {"SPEAKER_A": "Ana", "SPEAKER_B": "Bea"}
        )
        run_summary = json.loads((run_dir / "run_summary.json").read_text())
        self.assertEqual(
            run_summary["speaker_attribution"]["label_to_name"],
            {"SPEAKER_A": "Ana", "SPEAKER_B": "Bea"},
        )
        # Output turns carry the names; diarization.json keeps raw labels.
        self.assertEqual([t.speaker for t in result.raw_turns], ["Ana", "Bea"])
        diarization = json.loads((run_dir / "diarization.json").read_text())
        self.assertEqual(
            [s["label"] for s in diarization["spans"]], ["SPEAKER_A", "SPEAKER_B"]
        )

    def test_fewer_names_than_labels_no_error(self):
        roster = self.write_roster(["Ana"])
        with self._fake_diarization():
            result, _ = self.run_pipeline(roster_path=roster)
        self.assertEqual(
            result.speaker_attribution.label_to_name,
            {"SPEAKER_A": "Ana", "SPEAKER_B": "SPEAKER_B"},
        )


class TestRosterWithDetectionDisabled(PipelineDiarizationTestBase):
    """Task 6.2 at pipeline level: roster accepted and ignored."""

    def test_roster_ignored_constant_label(self):
        roster = self.write_roster(["Ana", "Bea"])
        result, run_dir = self.run_pipeline(roster_path=roster)
        self.assertEqual({t.speaker for t in result.raw_turns}, {"SPEAKER_0"})
        self.assertEqual(
            result.speaker_attribution.label_to_name, {"SPEAKER_0": "SPEAKER_0"}
        )
        self.assertEqual(result.speaker_attribution.detection_status, "disabled")


class StraddlingSegmentSTTEngine:
    """One word-timed segment covering two speakers (the 78% case)."""

    name = "stub"

    def __init__(self, model_size, device, compute_type, slice_seconds=180.0):
        pass

    def transcribe(self, audio_path, language=None):
        words = [
            WordTiming(word="alpha", start_seconds=0.5, end_seconds=0.9),
            WordTiming(word="beta", start_seconds=1.0, end_seconds=1.4),
            WordTiming(word="gamma", start_seconds=2.0, end_seconds=2.4),
            WordTiming(word="delta", start_seconds=2.5, end_seconds=2.9),
        ]
        segment = SttSegment(
            start_seconds=0.5,
            end_seconds=2.9,
            text="alpha beta gamma delta",
            words=words,
        )
        return BatchSttResult(segments=[segment], elapsed_seconds=0.1)


class TestStraddlingSegmentSplit(PipelineDiarizationTestBase):
    """Task 11.3: a segment straddling a speaker change becomes two turns."""

    def setUp(self):
        super().setUp()
        self.cfg["diarization"] = {"enabled": True}
        self._write_config()

    def test_straddling_segment_produces_turns_on_both_sides(self):
        spans = [
            SpeakerSpan(start_seconds=0.0, end_seconds=1.5, label="SPEAKER_A"),
            SpeakerSpan(start_seconds=1.9, end_seconds=3.0, label="SPEAKER_B"),
        ]
        with mock.patch.multiple(
            "voice_knowledge_lab.pipeline",
            build_stt_engine=_stt_engine_factory(StraddlingSegmentSTTEngine),
            TranscriptCleaner=StubCleaner,
            TextSummarizer=StubSummarizer,
            create=True,
        ), mock.patch(
            "voice_knowledge_lab.pipeline.run_diarization", return_value=spans
        ):
            result, run_dir = run_first_three_steps(
                audio_path=str(self.input_path), config_path=str(self.config_path)
            )

        self.assertEqual(len(result.raw_turns), 2)
        self.assertEqual(result.raw_turns[0].text, "alpha beta")
        self.assertEqual(result.raw_turns[0].speaker, "SPEAKER_A")
        self.assertEqual(result.raw_turns[1].text, "gamma delta")
        self.assertEqual(result.raw_turns[1].speaker, "SPEAKER_B")
        # Attribution survives cleaning too.
        self.assertEqual(
            [t.speaker for t in result.cleaned_turns], ["SPEAKER_A", "SPEAKER_B"]
        )
        on_disk = [
            json.loads(line)
            for line in (run_dir / "01_raw_turns.jsonl").read_text().splitlines()
        ]
        self.assertEqual([t["speaker"] for t in on_disk], ["SPEAKER_A", "SPEAKER_B"])


class TestIncrementalTurnArtifacts(PipelineDiarizationTestBase):
    """Tasks 8.1/8.2: incremental persistence on the turn flow."""

    def test_raw_turns_written_before_cleaning(self):
        # Task 8.1: 01_raw_turns.jsonl exists (append-only, one turn per line)
        # before the cleaning step even starts.
        _, run_dir = self.run_pipeline()
        snapshots = StubCleaner.snapshots
        self.assertEqual(len(snapshots), 1)
        # The cleaner received the raw turns that were already on disk.
        on_disk = [
            json.loads(line)
            for line in (run_dir / "01_raw_turns.jsonl").read_text().strip().splitlines()
        ]
        self.assertEqual([t.text for t in snapshots[0]], ["first voice", "second voice"])
        self.assertEqual([t["text"] for t in on_disk], ["first voice", "second voice"])
        self.assertEqual(len(on_disk), 2)  # one turn per line

    def test_summarizer_failure_keeps_raw_and_cleaned_turns(self):
        # Task 8.2: failure after cleaning leaves 01 and 02 on disk.
        from voice_knowledge_lab.schemas import PipelineStepError

        with self.assertRaises(PipelineStepError) as ctx:
            self.run_pipeline(summarizer=FailingSummarizer)
        exc = ctx.exception
        self.assertEqual(exc.step_name, "summarizer")
        names = sorted(p.name for p in exc.run_dir.iterdir())
        self.assertEqual(
            names,
            [
                "00_audio.wav",
                "01_raw_turns.jsonl",
                "02_cleaned_turns.json",
                "diarization.json",
                "progress.json",
                "triage.json",
            ],
        )
        cleaned = json.loads((exc.run_dir / "02_cleaned_turns.json").read_text())
        self.assertEqual([t["text"] for t in cleaned], ["FIRST VOICE", "SECOND VOICE"])


if __name__ == "__main__":
    unittest.main()