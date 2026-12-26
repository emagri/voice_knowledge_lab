"""Streaming pipeline orchestration.

Wires the streaming stages into worker threads connected by bounded queues:

    capture -> chunker -> STT -> cleaner

Design (see the change's design.md):

- **Bounded queues** (``queue.Queue``) decouple the stages so a slow
  downstream stage does not stall audio capture.
- **Degrade backpressure policy**: the raw transcript stays real-time and
  raw segments are never dropped. If the cleaning queue is full, chunks
  spill to an in-memory pending list (ordered FIFO) and are cleaned later,
  including finalization after end of stream.
- **Per-stage lag watermarks**: every stage records the stream time it has
  processed; ``lag_report()`` exposes ``lag = stream_time - watermark`` per
  stage. During a run, samples are written to ``<run_dir>/lag_metrics.jsonl``
  every ``pipeline.metrics_interval_seconds``.
- **Graceful shutdown** on end-of-stream or :meth:`StreamingPipeline.stop`:
  capture stops, the chunker flushes its buffer, and all queued work is
  drained, so nothing already processed (or in flight in the logs) is lost.
  The append-only logs are flushed after every append, so an interruption
  never loses transcribed or cleaned data.

Final artifacts written into the run directory:

- ``raw_transcript.jsonl`` / ``cleaned_transcript.jsonl`` (append-only logs)
- ``raw_transcript.txt`` / ``cleaned_transcript.txt`` (human-readable)
- ``lag_metrics.jsonl`` (periodic lag samples)
- ``stream_summary.json`` (timings, counts, final lag report)
"""

from __future__ import annotations

import json
import queue
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np

from .audio_source import AudioSource, AudioSourceError, build_source
from .chunker import AudioChunker, ChunkerConfig
from .incremental_cleaning import (
    CLEANED_LOG_FILENAME,
    CleanedTranscriptLog,
    IncrementalCleaner,
    write_cleaned_transcript,
)
from .incremental_stt import RAW_LOG_FILENAME, IncrementalTranscriber, RawTranscriptLog
from .models import AudioChunk

# Queue sentinels for the cleaning handoff (must not be confused with items).
_CLEAN_SENTINEL = object()
_NOTHING = object()


class StreamingPipeline:
    """Threaded producer/consumer pipeline: capture -> chunker -> STT -> cleaner.

    Dependencies are injected so the orchestrator is testable with fake
    sources, transcriber models, and LLM clients.
    """

    def __init__(
        self,
        source: AudioSource,
        transcriber: IncrementalTranscriber,
        cleaner: IncrementalCleaner,
        chunker_config: ChunkerConfig,
        sample_rate: int,
        queue_size: int = 16,
        metrics_interval_seconds: float | None = None,
        run_dir: str | Path | None = None,
        frame_duration_seconds: float = 0.1,
    ) -> None:
        self.source = source
        self.transcriber = transcriber
        self.cleaner = cleaner
        self.sample_rate = sample_rate
        self.run_dir = Path(run_dir) if run_dir is not None else None
        self.frame_duration_seconds = frame_duration_seconds

        self._frame_queue: queue.Queue = queue.Queue(maxsize=max(4, queue_size * 4))
        self._chunk_queue: queue.Queue = queue.Queue(maxsize=max(1, queue_size))
        self._clean_queue: queue.Queue = queue.Queue(maxsize=max(1, queue_size))

        self._chunker = AudioChunker(chunker_config, sample_rate)

        # Cleaning spill (degrade policy): ordered FIFO of chunks waiting for
        # the cleaner when the bounded clean queue is full.
        self._clean_spill_lock = threading.Lock()
        self._clean_spill: list[dict] = []
        self._clean_done = False  # True once the sentinel was seen and spill draining
        self._spill_high_water = 0

        # Watermarks (stream seconds processed by each stage).
        self._capture_seconds = 0.0
        self._chunker_seconds = 0.0
        self._fed_samples = 0
        self._stt_seconds = 0.0
        self._cleaner_seconds = 0.0

        self._stop = threading.Event()
        self._done = threading.Event()
        self._source_error: BaseException | None = None
        self._stt_error: BaseException | None = None
        self._cleaner_error: BaseException | None = None

        self._metrics_interval = metrics_interval_seconds

    # -- public API ---------------------------------------------------------

    def stop(self) -> None:
        """Request a graceful shutdown; all queued/in-flight work still drains."""
        self._stop.set()

    def lag_report(self) -> dict[str, Any]:
        """Per-stage lag: stream time minus the stage's last processed time."""
        capture = self._capture_seconds
        report: dict[str, Any] = {"stream_time_seconds": round(capture, 3)}
        for stage, watermark in (
            ("chunker", self._chunker_seconds),
            ("stt", self._stt_seconds),
            ("cleaner", self._cleaner_seconds),
        ):
            report[stage] = {
                "watermark_seconds": round(watermark, 3),
                "lag_seconds": round(max(0.0, capture - watermark), 3),
            }
        report["clean_spill_high_water"] = self._spill_high_water
        return report

    def run(self) -> dict[str, Any]:
        """Run all stages to completion; returns a summary dict."""
        self.source.open()
        started = time.perf_counter()

        threads = [
            threading.Thread(target=self._capture_loop, name="capture", daemon=True),
            threading.Thread(target=self._chunker_loop, name="chunker", daemon=True),
            threading.Thread(target=self._stt_loop, name="stt", daemon=True),
            threading.Thread(target=self._cleaner_loop, name="cleaner", daemon=True),
        ]
        metrics_thread = None
        if self._metrics_interval and self.run_dir is not None:
            metrics_thread = threading.Thread(
                target=self._metrics_loop, name="metrics", daemon=True
            )
            metrics_thread.start()

        for t in threads:
            t.start()
        try:
            for t in threads:
                t.join()
        except KeyboardInterrupt:
            # Graceful shutdown (Ctrl-C): stop capture, drain everything
            # already queued or in flight so processed data is not lost.
            self.stop()
            for t in threads:
                t.join()
        self._done.set()
        if metrics_thread is not None:
            metrics_thread.join(timeout=1.0)

        elapsed = time.perf_counter() - started
        summary = self._write_final_artifacts(elapsed)
        self.source.close()

        if self._source_error is not None:
            raise self._source_error
        return summary

    # -- stage threads ------------------------------------------------------

    def _frames_per_read(self) -> int:
        return max(1, int(self.sample_rate * self.frame_duration_seconds))

    def _capture_loop(self) -> None:
        n = self._frames_per_read()
        samples_fed = 0
        try:
            while not self._stop.is_set():
                frames = self.source.read_frames(n)
                if frames is None or len(frames) == 0:
                    break  # end of stream
                samples_fed += len(frames)
                self._capture_seconds = samples_fed / self.sample_rate
                if not self._put_interruptible(self._frame_queue, frames):
                    break
        except AudioSourceError as exc:
            self._source_error = exc
        finally:
            # Unblock the chunker; it flushes and forwards the sentinel.
            self._frame_queue.put(None)

    def _chunker_loop(self) -> None:
        try:
            while True:
                frames = self._frame_queue.get()
                if frames is None:
                    break
                self._fed_samples += len(frames)
                self._chunker_seconds = self._fed_samples / self.sample_rate
                for chunk in self._chunker.feed(frames):
                    if not self._put_interruptible(self._chunk_queue, chunk):
                        break
                else:
                    continue
                break  # stopped while feeding chunks
            for chunk in self._chunker.finalize():
                self._put_interruptible(self._chunk_queue, chunk)
        finally:
            self._chunk_queue.put(None)

    def _stt_loop(self) -> None:
        try:
            while True:
                chunk = self._chunk_queue.get()
                if chunk is None:
                    break
                try:
                    segments = self.transcriber.transcribe_chunk(chunk)
                except Exception as exc:  # surfaced, never silent
                    self._stt_error = exc
                    continue
                self._stt_seconds = chunk.end_seconds
                text = " ".join(s.text for s in segments).strip()
                if text:
                    self._enqueue_clean(
                        {
                            "chunk_index": chunk.index,
                            "text": text,
                            "start_seconds": chunk.start_seconds,
                            "end_seconds": chunk.end_seconds,
                        }
                    )
        except Exception as exc:
            self._stt_error = exc
        finally:
            self._enqueue_clean(_CLEAN_SENTINEL)

    def _enqueue_clean(self, item: Any) -> None:
        """Bounded-queue put with ordered spill overflow (degrade policy)."""
        if item is _CLEAN_SENTINEL:
            self._clean_queue.put(_CLEAN_SENTINEL)
            return
        with self._clean_spill_lock:
            if not self._clean_spill and not self._clean_queue.full():
                self._clean_queue.put_nowait(item)
                return
            self._clean_spill.append(item)
            self._spill_high_water = max(self._spill_high_water, len(self._clean_spill))

    def _next_clean_item(self) -> Any:
        """Queue-first, spill-second: preserves stream order of items."""
        if self._clean_done:
            with self._clean_spill_lock:
                if self._clean_spill:
                    return self._clean_spill.pop(0)
            return None
        try:
            item = self._clean_queue.get(timeout=0.05)
        except queue.Empty:
            with self._clean_spill_lock:
                if self._clean_spill:
                    return self._clean_spill.pop(0)
            return _NOTHING
        if item is _CLEAN_SENTINEL:
            with self._clean_spill_lock:
                if self._clean_spill:
                    self._clean_done = True
                    return self._clean_spill.pop(0)
            return None
        return item

    def _cleaner_loop(self) -> None:
        while True:
            item = self._next_clean_item()
            if item is _NOTHING:
                continue
            if item is None:
                break
            try:
                self.cleaner.clean_chunk(
                    chunk_index=item["chunk_index"],
                    raw_text=item["text"],
                    start_seconds=item["start_seconds"],
                    end_seconds=item["end_seconds"],
                )
                self._cleaner_seconds = item["end_seconds"]
            except Exception as exc:
                self._cleaner_error = exc  # surfaced in the summary, never silent

    # -- metrics -------------------------------------------------------------

    def _metrics_loop(self) -> None:
        while not self._done.wait(self._metrics_interval):
            self._write_metrics_sample()

    def _write_metrics_sample(self) -> None:
        assert self.run_dir is not None
        sample = {"timestamp": datetime.now().isoformat(timespec="seconds")}
        sample.update(self.lag_report())
        with (self.run_dir / "lag_metrics.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(sample) + "\n")
            f.flush()

    # -- helpers -------------------------------------------------------------

    def _put_interruptible(self, q: queue.Queue, item: Any) -> bool:
        """Blocking put that gives up if :meth:`stop` was called. False = stopped."""
        while True:
            if self._stop.is_set():
                return False
            try:
                q.put(item, timeout=0.05)
                return True
            except queue.Full:
                continue

    def _write_final_artifacts(self, elapsed: float) -> dict[str, Any]:
        summary: dict[str, Any] = {
            # Ingestion mode (change rationalize-modes-and-target-language).
            "mode": "stream",
            "source": getattr(self.source, "location", None),
            "wall_clock_seconds": round(elapsed, 2),
            "lag": self.lag_report(),
            "errors": {
                "source": repr(self._source_error) if self._source_error else None,
                "stt": repr(self._stt_error) if self._stt_error else None,
                "cleaner": repr(self._cleaner_error) if self._cleaner_error else None,
            },
        }
        if self.run_dir is None:
            return summary

        raw_log = RawTranscriptLog(self.run_dir / RAW_LOG_FILENAME)
        raw_segments = raw_log.read_all()
        summary["raw_segment_count"] = len(raw_segments)
        (self.run_dir / "raw_transcript.txt").write_text(
            "\n".join(s.text for s in raw_segments) + ("\n" if raw_segments else ""),
            encoding="utf-8",
        )

        cleaned_log = CleanedTranscriptLog(self.run_dir / CLEANED_LOG_FILENAME)
        cleaned = cleaned_log.read_all()
        summary["cleaned_segment_count"] = len(cleaned)
        write_cleaned_transcript(cleaned_log, self.run_dir / "cleaned_transcript.txt")

        self._write_metrics_sample()
        (self.run_dir / "stream_summary.json").write_text(
            json.dumps(summary, indent=2) + "\n", encoding="utf-8"
        )
        return summary


def run_streaming_pipeline(
    config_path: str | Path = "config/pipeline.yaml",
    language: str | None = None,
    run_dir: str | Path | None = None,
    *,
    source: AudioSource | None = None,
    stt_model: Any | None = None,
    llm_client: Any | None = None,
) -> tuple[Path, dict[str, Any]]:
    """Build and run the streaming pipeline from a YAML config.

    ``source``, ``stt_model``, and ``llm_client`` may be injected for tests;
    otherwise they are built from the config (file replay / faster-whisper /
    local LLM server). Returns ``(run_dir, summary)``.
    """
    from .llm_client import LlamaServerClient  # local import keeps fakes easy
    from .pipeline import load_config
    from .stt import SpeechToTextEngine

    cfg = load_config(config_path)

    if run_dir is None:
        runs_root = cfg.get("output", {}).get("runs_dir", "data/runs")
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        run_dir = Path(runs_root) / f"{stamp}_stream"
    run_dir = Path(run_dir)
    run_dir.mkdir(parents=True, exist_ok=True)

    if source is None:
        source = build_source(cfg["source"])
    source_cfg = cfg.get("source", {})
    sample_rate = int(source_cfg.get("sample_rate", 16000))
    chunker_config = ChunkerConfig.from_config(cfg.get("chunking"))

    if stt_model is None:
        stt_cfg = cfg["stt"]
        stt_model = SpeechToTextEngine(
            model_size=stt_cfg["model_size"],
            device=stt_cfg.get("device", "cpu"),
            compute_type=stt_cfg.get("compute_type", "int8"),
        ).model
    raw_log = RawTranscriptLog(run_dir / RAW_LOG_FILENAME)
    transcriber = IncrementalTranscriber(
        model=stt_model,
        log=raw_log,
        language=language,
        overlap_seconds=chunker_config.overlap_seconds,
    )

    if llm_client is None:
        llm_cfg = cfg["llm"]
        cleaner_cfg = llm_cfg["steps"]["cleaner"]
        llm_client = LlamaServerClient(
            base_url=cleaner_cfg.get("base_url") or llm_cfg["default_base_url"],
            api_key=cleaner_cfg.get("api_key") or llm_cfg.get("default_api_key", "local"),
            timeout_seconds=llm_cfg.get("timeout_seconds", 120.0),
        )
    pipe_cfg = cfg.get("pipeline", {})
    cleaner_model = pipe_cfg.get("cleaner", {}).get("model") or cfg["llm"]["steps"]["cleaner"]["model"]
    cleaned_log = CleanedTranscriptLog(run_dir / CLEANED_LOG_FILENAME)
    cleaner = IncrementalCleaner(
        client=llm_client,
        model=cleaner_model,
        log=cleaned_log,
        temperature=cfg["llm"]["steps"]["cleaner"].get("temperature", 0.3),
        context_window_sentences=pipe_cfg.get("cleaner", {}).get(
            "context_window_sentences", 3
        ),
    )

    pipeline = StreamingPipeline(
        source=source,
        transcriber=transcriber,
        cleaner=cleaner,
        chunker_config=chunker_config,
        sample_rate=sample_rate,
        queue_size=int(pipe_cfg.get("queue_size", 16)),
        metrics_interval_seconds=pipe_cfg.get("metrics_interval_seconds"),
        run_dir=run_dir,
        frame_duration_seconds=float(source_cfg.get("frame_duration_seconds", 0.1)),
    )
    summary = pipeline.run()
    return run_dir, summary