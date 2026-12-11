"""Rolling-buffer audio chunker for the streaming pipeline.

Segments a continuous stream of float32 mono PCM into STT-ready
:class:`~voice_knowledge_lab.models.AudioChunk` objects:

- **Pause boundary**: a run of low-energy (silent) frames longer than
  ``pause_threshold_seconds`` emits the accumulated audio as a chunk, so
  chunks align with natural speech breaks. Silence is detected with a simple
  RMS energy threshold (``silence_rms_threshold``) on analysis hops.
- **Maximum duration cap**: when the buffer reaches ``max_duration_seconds``
  without a pause, a chunk is emitted anyway so chunks stay bounded.
- **Boundary overlap**: every chunk after the first prepends the previous
  chunk's tail (``overlap_seconds``) for STT/cleaning context.
- **Continuous coverage**: a chunk's audio always starts where the previous
  one ended minus the overlap, so the union of chunk time ranges covers the
  stream without gaps and no frames are dropped.
- **Time metadata**: each chunk carries ``start_seconds``/``end_seconds``
  offsets within the source audio.

Configuration (defaults below must match ``ChunkerConfig``):

.. code-block:: yaml

    chunking:
      max_duration_seconds: 30.0
      pause_threshold_seconds: 0.8
      overlap_seconds: 0.5
      silence_rms_threshold: 0.005
      min_duration_seconds: 3.0

Usage:

.. code-block:: python

    chunker = AudioChunker(ChunkerConfig(), sample_rate=16000)
    for frames in source_frames:          # float32 mono arrays
        for chunk in chunker.feed(frames):
            transcribe(chunk)
    for chunk in chunker.finalize():      # flush the remaining buffer
        transcribe(chunk)

Fine segmentation into sentence-level segments happens downstream, inside
faster-whisper's VAD (``vad_filter=True``); this chunker is intentionally
coarse.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .models import AudioChunk


@dataclass
class ChunkerConfig:
    """Chunker settings; defaults mirror the ``chunking:`` config section."""

    max_duration_seconds: float = 30.0
    pause_threshold_seconds: float = 0.8
    overlap_seconds: float = 0.5
    silence_rms_threshold: float = 0.005
    min_duration_seconds: float = 3.0
    analysis_hop_ms: float = 20.0  # RMS analysis hop

    @classmethod
    def from_config(cls, cfg: dict | None) -> "ChunkerConfig":
        cfg = cfg or {}
        return cls(
            max_duration_seconds=float(cfg.get("max_duration_seconds", 30.0)),
            pause_threshold_seconds=float(cfg.get("pause_threshold_seconds", 0.8)),
            overlap_seconds=float(cfg.get("overlap_seconds", 0.5)),
            silence_rms_threshold=float(cfg.get("silence_rms_threshold", 0.005)),
            min_duration_seconds=float(cfg.get("min_duration_seconds", 3.0)),
        )


class AudioChunker:
    """Stateful chunker: feed it frames, get chunks back."""

    def __init__(self, config: ChunkerConfig, sample_rate: int) -> None:
        self.config = config
        self.sample_rate = sample_rate
        self._buffer: list[np.ndarray] = []
        self._buf_len = 0            # samples currently buffered
        self._pos = 0                # absolute stream offset of buffer start (samples)
        self._analyzed = 0           # samples of buffered audio already analyzed
        self._silence_run = 0        # consecutive silent samples at buffer end
        self._saw_speech = False     # any non-silent audio since last emit
        self._next_index = 0

        self._max_samples = int(config.max_duration_seconds * sample_rate)
        self._pause_samples = int(config.pause_threshold_seconds * sample_rate)
        self._overlap_samples = min(int(config.overlap_seconds * sample_rate), self._max_samples)
        self._min_samples = int(config.min_duration_seconds * sample_rate)
        self._hop = max(1, int(config.analysis_hop_ms * sample_rate / 1000.0))

    def feed(self, frames: np.ndarray) -> list[AudioChunk]:
        """Add frames to the rolling buffer; return any chunks emitted."""
        frames = np.asarray(frames, dtype=np.float32)
        if frames.size:
            self._buffer.append(frames)
            self._buf_len += len(frames)
        return self._analyze_and_emit()

    def finalize(self) -> list[AudioChunk]:
        """Flush any remaining buffered audio as a final chunk."""
        if self._buf_len > 0:
            return [self._emit()]
        return []

    # -- internals ---------------------------------------------------------

    def _analyze_and_emit(self) -> list[AudioChunk]:
        chunks: list[AudioChunk] = []
        while True:
            end = self._analyzed + self._hop
            if end > self._buf_len:
                break
            hop = self._buffer_slice(self._analyzed, self._hop)
            rms = float(np.sqrt(np.mean(np.square(hop)))) if hop.size else 0.0
            if rms < self.config.silence_rms_threshold:
                self._silence_run += hop.size
            else:
                self._silence_run = 0
                self._saw_speech = True
            self._analyzed = end

            pause_reached = (
                self._silence_run >= self._pause_samples
                and self._saw_speech
                and self._buf_len >= self._min_samples
            )
            cap_reached = self._buf_len >= self._max_samples
            if pause_reached or cap_reached:
                chunks.append(self._emit())
        return chunks

    def _buffer_slice(self, offset: int, length: int) -> np.ndarray:
        """Return ``length`` samples starting at buffer-relative ``offset``.

        Nothing is ever dropped from the buffer head, so ``offset`` indexes
        directly into the concatenated buffer.
        """
        out: list[np.ndarray] = []
        remaining = length
        start = offset
        for part in self._buffer:
            part_len = len(part)
            if start >= part_len:
                start -= part_len
                continue
            take = min(remaining, part_len - start)
            out.append(part[start:start + take])
            remaining -= take
            start = 0
            if remaining <= 0:
                break
        return np.concatenate(out) if out else np.zeros(0, dtype=np.float32)

    def _emit(self) -> AudioChunk:
        samples = np.concatenate(self._buffer)
        start = self._pos
        end = start + len(samples)
        chunk = AudioChunk.from_samples(
            index=self._next_index,
            samples=samples,
            sample_rate=self.sample_rate,
            start_seconds=start / self.sample_rate,
        )
        self._next_index += 1

        # Keep the overlap tail: the next chunk starts overlap_samples earlier.
        if self._overlap_samples and len(samples) > self._overlap_samples:
            tail = samples[-self._overlap_samples :]
            self._buffer = [tail]
            self._pos = end - self._overlap_samples
        else:
            self._buffer = []
            self._pos = end
        self._buf_len = self._overlap_samples if self._buffer else 0
        self._analyzed = 0
        self._silence_run = 0
        self._saw_speech = False
        return chunk