"""Data models for the streaming pipeline.

Two core models, consistent with the pydantic style of ``schemas.py``:

- :class:`AudioChunk` — a segment of PCM audio (float32, mono) cut from the
  live stream, carrying its start/end offsets in the source audio.
- :class:`TranscriptSegment` — a transcribed segment appended to the raw
  transcript log, carrying its absolute time offsets in the source audio.
- :class:`CleanedSegment` — a cleaned chunk appended to the cleaned
  transcript log, carrying the time range of the audio it came from.

``AudioChunk.samples`` is excluded from serialization (it is large binary
payload); JSON round-trips of chunks carry metadata only. Reconstruct sample
arrays with ``np.frombuffer(chunk.samples.tobytes(), dtype=np.float32)``.
"""

from __future__ import annotations

import numpy as np
from pydantic import BaseModel, ConfigDict, Field


class AudioChunk(BaseModel):
    """A STT-ready chunk of PCM audio from the live stream.

    ``samples`` is float32 mono PCM at ``sample_rate``, covering the
    half-open time interval ``[start_seconds, end_seconds)`` of the source.
    """

    model_config = ConfigDict(arbitrary_types_allowed=True)

    index: int
    start_seconds: float
    end_seconds: float
    sample_rate: int
    samples: np.ndarray = Field(
        repr=False,
        exclude=True,
        default_factory=lambda: np.zeros(0, dtype=np.float32),
    )

    @property
    def duration_seconds(self) -> float:
        return self.end_seconds - self.start_seconds

    @classmethod
    def from_samples(
        cls,
        index: int,
        samples: np.ndarray,
        sample_rate: int,
        start_seconds: float,
    ) -> "AudioChunk":
        """Build a chunk from a raw float32 sample array and its stream offset."""
        samples = np.ascontiguousarray(samples, dtype=np.float32)
        return cls(
            index=index,
            start_seconds=float(start_seconds),
            end_seconds=float(start_seconds) + len(samples) / sample_rate,
            sample_rate=sample_rate,
            samples=samples,
        )


class TranscriptSegment(BaseModel):
    """A raw transcribed segment, with absolute offsets in the source audio."""

    chunk_index: int
    start_seconds: float
    end_seconds: float
    text: str
    language: str | None = None


class CleanedSegment(BaseModel):
    """A cleaned transcript chunk, with the time range of its source audio."""

    chunk_index: int
    start_seconds: float
    end_seconds: float
    text: str