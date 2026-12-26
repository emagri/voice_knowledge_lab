"""Integration tests for the streaming pipeline orchestration (tasks 6.1-6.5).

Stages are exercised end-to-end (capture -> chunker -> STT -> cleaner) with
fake sources, a fake STT model, and a fake LLM client; only the orchestration
under test is real.
"""

import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy as np

from voice_knowledge_lab.audio_source import AudioSource
from voice_knowledge_lab.chunker import ChunkerConfig
from voice_knowledge_lab.cli import main as cli_main
from voice_knowledge_lab.incremental_cleaning import (
    CLEANED_LOG_FILENAME,
    CleanedTranscriptLog,
    IncrementalCleaner,
)
from voice_knowledge_lab.incremental_stt import (
    RAW_LOG_FILENAME,
    IncrementalTranscriber,
    RawTranscriptLog,
)
from voice_knowledge_lab.schemas import StepResult
from voice_knowledge_lab.streaming_pipeline import StreamingPipeline

SAMPLE_RATE = 16000


class FakeSource(AudioSource):
    """Synthetic stream: tone bursts separated by silence, emitted instantly."""

    sample_rate = SAMPLE_RATE

    def __init__(self, n_bursts: int = 3, burst_seconds: float = 4.0,
                 gap_seconds: float = 1.2, amplitude: float = 0.3):
        burst = (amplitude * np.sin(2 * np.pi * 440 * np.arange(int(burst_seconds * SAMPLE_RATE))
                 / SAMPLE_RATE)).astype(np.float32)
        gap = np.zeros(int(gap_seconds * SAMPLE_RATE), dtype=np.float32)
        self._audio = np.concatenate([np.concatenate([burst, gap]) for _ in range(n_bursts)])
        self._pos = 0
        self.location = "<fake>"

    def open(self) -> None:
        self._pos = 0

    def read_frames(self, num_frames: int) -> np.ndarray:
        out = self._audio[self._pos:self._pos + num_frames]
        self._pos += len(out)
        return out if len(out) else np.zeros(0, dtype=np.float32)

    def close(self) -> None:
        pass


class FakeSegment:
    def __init__(self, text: str, start: float, end: float):
        self.text = text
        self.start = start
        self.end = end


class FakeSTTModel:
    """faster-whisper-shaped fake: two segments per chunk (start 1.5s+ so
    the overlap-duplicate suppression keeps at least one per chunk)."""

    def __init__(self, delay: float = 0.0):
        self.delay = delay
        self.calls = 0

    def transcribe(self, audio, language=None, vad_filter=True):
        time.sleep(self.delay)
        info = SimpleNamespace(language="it")
        rms = float(np.sqrt(np.mean(np.square(audio)))) if len(audio) else 0.0
        if rms < 0.05:  # mimic VAD: silence yields no segments
            return iter([]), info
        self.calls += 1
        dur = len(audio) / SAMPLE_RATE
        segments = [
            FakeSegment(f"primissimo {self.calls}.", 0.0, min(1.0, dur)),
            FakeSegment(f"segmento di prova {self.calls}.", 1.5, min(3.0, dur)),
        ]
        return iter(segments), info


class FakeClient:
    """LLM client stand-in: echoes cleaned text; optionally gated."""

    def __init__(self, delay: float = 0.0, gate: threading.Event | None = None):
        self.delay = delay
        self.gate = gate
        self.calls = 0
        self.lock = threading.Lock()

    def chat(self, step_name, model, system_prompt, user_prompt, temperature=0.3):
        if self.gate is not None:
            self.gate.wait(timeout=30)
        time.sleep(self.delay)
        with self.lock:
            self.calls += 1
            n = self.calls
        return StepResult(step_name=step_name, content=f"PULITO {n}.",
                          elapsed_seconds=0.0, metadata={})


def make_chunker_config() -> ChunkerConfig:
    return ChunkerConfig(
        max_duration_seconds=10.0,
        pause_threshold_seconds=0.5,
        overlap_seconds=0.25,
        silence_rms_threshold=0.05,
        min_duration_seconds=1.0,
    )


class PipelineFixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run_dir = Path(self.tmp.name) / "run"
        self.run_dir.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def build(self, source, stt_model, client, **overrides):
        raw_log = RawTranscriptLog(self.run_dir / RAW_LOG_FILENAME)
        cleaned_log = CleanedTranscriptLog(self.run_dir / CLEANED_LOG_FILENAME)
        transcriber = IncrementalTranscriber(
            model=stt_model, log=raw_log, language="it", overlap_seconds=0.25
        )
        cleaner = IncrementalCleaner(client=client, model="fake-model", log=cleaned_log)
        kwargs = dict(
            queue_size=4,
            metrics_interval_seconds=None,
            run_dir=self.run_dir,
            frame_duration_seconds=0.1,
        )
        kwargs.update(overrides)
        pipeline = StreamingPipeline(
            source=source,
            transcriber=transcriber,
            cleaner=cleaner,
            chunker_config=make_chunker_config(),
            sample_rate=SAMPLE_RATE,
            **kwargs,
        )
        return pipeline, raw_log, cleaned_log


class TestFrameFlowThroughAllStages(PipelineFixture):
    """Task 6.1: frames flow capture -> chunker -> STT -> cleaner."""

    def test_eos_run_produces_raw_and_cleaned_transcripts(self):
        source = FakeSource(n_bursts=3)
        stt_model = FakeSTTModel()
        client = FakeClient()
        pipeline, raw_log, cleaned_log = self.build(source, stt_model, client)

        summary = pipeline.run()

        raw = raw_log.read_all()
        self.assertGreaterEqual(len(raw), 3)
        # Stream order: segments are appended in non-decreasing time order.
        ends = [s.end_seconds for s in raw]
        self.assertEqual(ends, sorted(ends))
        chunk_indices = sorted({s.chunk_index for s in raw})
        self.assertEqual(chunk_indices, [0, 1, 2])
        for s in raw:
            self.assertTrue(s.text.strip())

        cleaned = cleaned_log.read_all()
        self.assertEqual([c.chunk_index for c in cleaned], [0, 1, 2])
        self.assertEqual([c.text for c in cleaned], ["PULITO 1.", "PULITO 2.", "PULITO 3."])

        # Final artifacts exist under the run dir.
        for name in (RAW_LOG_FILENAME, CLEANED_LOG_FILENAME,
                     "raw_transcript.txt", "cleaned_transcript.txt",
                     "stream_summary.json"):
            self.assertTrue((self.run_dir / name).exists(), f"missing {name}")
        self.assertEqual(summary["raw_segment_count"], len(raw))
        self.assertEqual(summary["cleaned_segment_count"], len(cleaned))
        self.assertIsNone(summary["errors"]["stt"])
        self.assertIsNone(summary["errors"]["cleaner"])
        # The summary records the ingestion mode (change
        # rationalize-modes-and-target-language).
        self.assertEqual(summary["mode"], "stream")


class TestBackpressureDegradation(PipelineFixture):
    """Task 6.2: a slow cleaner spills chunks; raw segments are never lost."""

    def test_slow_cleaner_spills_and_drains_without_losing_raw(self):
        gate = threading.Event()
        client = FakeClient(gate=gate)
        source = FakeSource(n_bursts=5)
        stt_model = FakeSTTModel()
        # Tiny clean queue (size 2): with the cleaner gated, items beyond the
        # one held by the cleaner must spill to the pending list.
        pipeline, raw_log, cleaned_log = self.build(
            source, stt_model, client, queue_size=2
        )

        result = {}

        def run():
            try:
                result["summary"] = pipeline.run()
            except BaseException as exc:  # pragma: no cover - failure path
                result["error"] = exc

        thread = threading.Thread(target=run, daemon=True)
        thread.start()

        # Wait until all five chunks are transcribed while the cleaner is gated.
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            if len({s.chunk_index for s in raw_log.read_all()}) >= 5:
                break
            time.sleep(0.05)
        raw_while_gated = raw_log.read_all()
        self.assertEqual(sorted({s.chunk_index for s in raw_while_gated}), [0, 1, 2, 3, 4])
        self.assertEqual(client.calls, 0, "cleaner should still be gated")
        report = pipeline.lag_report()
        self.assertGreater(report["clean_spill_high_water"], 0, "expected spill")
        self.assertGreater(report["stt"]["watermark_seconds"], 0)
        self.assertGreater(report["cleaner"]["lag_seconds"], 0)

        # Release the cleaner: everything drains in stream order, nothing lost.
        gate.set()
        thread.join(timeout=60)
        self.assertNotIn("error", result)

        raw_after = raw_log.read_all()
        self.assertEqual(len(raw_after), len(raw_while_gated))
        cleaned = cleaned_log.read_all()
        self.assertEqual([c.chunk_index for c in cleaned], [0, 1, 2, 3, 4])
        self.assertEqual([c.text for c in cleaned],
                         [f"PULITO {i}." for i in range(1, 6)])
        self.assertEqual(result["summary"]["lag"]["clean_spill_high_water"],
                         report["clean_spill_high_water"])


class TestLagMetrics(PipelineFixture):
    """Task 6.3: per-stage lag watermarks are computed and written."""

    def test_lag_samples_written_during_run(self):
        gate = threading.Event()
        source = FakeSource(n_bursts=3)
        pipeline, _, _ = self.build(
            source, FakeSTTModel(), FakeClient(gate=gate),
            metrics_interval_seconds=0.05,
        )

        thread = threading.Thread(target=pipeline.run, daemon=True)
        thread.start()

        metrics_path = self.run_dir / "lag_metrics.jsonl"
        deadline = time.monotonic() + 15
        samples = []
        while time.monotonic() < deadline:
            if metrics_path.exists():
                samples = [json.loads(l) for l in
                           metrics_path.read_text().splitlines() if l.strip()]
                if samples:
                    break
            time.sleep(0.05)

        self.assertTrue(samples, "no lag metrics written")
        sample = samples[0]
        self.assertIn("stream_time_seconds", sample)
        for stage in ("chunker", "stt", "cleaner"):
            self.assertIn("watermark_seconds", sample[stage])
            self.assertIn("lag_seconds", sample[stage])
            self.assertGreaterEqual(sample[stage]["lag_seconds"], 0)
        self.assertIn("clean_spill_high_water", sample)

        gate.set()
        thread.join(timeout=60)
        summary = json.loads((self.run_dir / "stream_summary.json").read_text())
        self.assertIn("lag", summary)
        self.assertGreater(summary["lag"]["stream_time_seconds"], 0)
        self.assertEqual(summary["mode"], "stream")


class TestGracefulShutdown(PipelineFixture):
    """Task 6.4: stop() preserves all data processed up to that point."""

    def test_stop_drains_queues_and_keeps_logs_consistent(self):
        source = FakeSource(n_bursts=12)  # long enough to interrupt mid-stream
        pipeline, raw_log, cleaned_log = self.build(source, FakeSTTModel(), FakeClient())

        thread = threading.Thread(target=pipeline.run, daemon=True)
        thread.start()

        # Interrupt once at least two chunks have been transcribed.
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            if len({s.chunk_index for s in raw_log.read_all()}) >= 2:
                break
            time.sleep(0.05)
        pipeline.stop()
        thread.join(timeout=60)
        self.assertFalse(thread.is_alive(), "pipeline did not shut down")

        # Logs remain valid JSONL and cleaned is an in-order prefix of raw.
        raw = raw_log.read_all()
        cleaned = cleaned_log.read_all()
        self.assertTrue(raw)
        self.assertEqual([c.chunk_index for c in cleaned],
                         sorted({s.chunk_index for s in raw})[:len(cleaned)])
        summary = json.loads((self.run_dir / "stream_summary.json").read_text())
        self.assertIsNone(summary["errors"]["stt"])
        self.assertIsNone(summary["errors"]["cleaner"])
        # Capture stopped early: stream time is well below the full 12 bursts.
        self.assertLess(summary["lag"]["stream_time_seconds"], 12 * 5.2)

    def test_source_error_is_surfaced_after_drain(self):
        from voice_knowledge_lab.audio_source import AudioSourceError

        class BrokenSource(FakeSource):
            def read_frames(self, num_frames):
                if self._pos >= int(2 * SAMPLE_RATE):
                    raise AudioSourceError("stream disconnected")
                return super().read_frames(num_frames)

        pipeline, raw_log, _ = self.build(BrokenSource(n_bursts=6), FakeSTTModel(), FakeClient())
        with self.assertRaises(AudioSourceError):
            pipeline.run()
        # Everything captured before the error was still transcribed.
        self.assertTrue(raw_log.read_all())


class TestStreamCliFlag(unittest.TestCase):
    """CLI exposes the streaming pipeline via --mode stream
    (change rationalize-modes-and-target-language; formerly --stream)."""

    def test_stream_mode_routes_to_streaming_pipeline(self):
        fake_summary = {"lag": {"stream_time_seconds": 1.0,
                                "chunker": {"lag_seconds": 0.0},
                                "stt": {"lag_seconds": 0.5},
                                "cleaner": {"lag_seconds": 2.0}}}
        with mock.patch(
            "voice_knowledge_lab.cli.run_streaming_pipeline",
            return_value=(Path("data/runs/x_stream"), fake_summary),
        ) as run_streaming:
            with mock.patch.object(
                sys, "argv",
                ["voice-knowledge-lab", "--mode", "stream", "--config", "custom.yaml",
                 "--language", "it"],
            ):
                cli_main()
        run_streaming.assert_called_once_with(config_path="custom.yaml", language="it")

    def test_audio_still_required_in_batch_mode(self):
        with mock.patch.object(sys, "argv", ["voice-knowledge-lab"]):
            with self.assertRaises(SystemExit):
                cli_main()


if __name__ == "__main__":
    unittest.main()