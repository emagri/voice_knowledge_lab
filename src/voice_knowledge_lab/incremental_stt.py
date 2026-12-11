"""Incremental transcription for the streaming pipeline.

Transcribes each :class:`~voice_knowledge_lab.models.AudioChunk` as it
arrives (reusing faster-whisper with ``vad_filter=True`` for fine
sentence-level segmentation inside the chunk) and appends the results to an
append-only raw transcript log.

Raw transcript log format
-------------------------

Location: ``<run_dir>/raw_transcript.jsonl`` inside a run directory under
``output.runs_dir`` (default ``data/runs/<timestamp>_stream/``).

Format: JSON Lines (one JSON object per line, UTF-8), appended in stream
order; each line is a serialized
:class:`~voice_knowledge_lab.models.TranscriptSegment`:

.. code-block:: json

    {"chunk_index": 0, "start_seconds": 12.34, "end_seconds": 15.6, "text": "...", "language": "it"}

Offsets are absolute seconds within the source audio. The file is flushed
after every append, so a crash only loses in-flight work.

Resume
------

:func:`resume_from_log` reads the last written segment and returns
``(last_chunk_index, last_end_seconds)`` so a restarted worker can skip
chunks already transcribed and continue from the last written offset.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from .models import AudioChunk, TranscriptSegment

RAW_LOG_FILENAME = "raw_transcript.jsonl"


class RawTranscriptLog:
    """Append-only JSONL writer for raw transcript segments."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def append(self, segment: TranscriptSegment) -> None:
        with self.path.open("a", encoding="utf-8") as f:
            f.write(segment.model_dump_json() + "\n")
            f.flush()

    def read_all(self) -> list[TranscriptSegment]:
        if not self.path.exists():
            return []
        segments = []
        with self.path.open("r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    segments.append(TranscriptSegment.model_validate_json(line))
        return segments

    def last_segment(self) -> TranscriptSegment | None:
        if not self.path.exists():
            return None
        last = None
        with self.path.open("r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    last = TranscriptSegment.model_validate_json(line)
        return last


def resume_from_log(path: str | Path) -> tuple[int, float]:
    """Return ``(last_chunk_index, last_end_seconds)`` from a raw log.

    Returns ``(-1, 0.0)`` when the log does not exist or is empty, meaning
    "nothing transcribed yet".
    """
    log = RawTranscriptLog(path)
    last = log.last_segment()
    if last is None:
        return -1, 0.0
    return last.chunk_index, last.end_seconds


class IncrementalTranscriber:
    """Transcribes chunks as they arrive and appends segments to the raw log.

    ``model`` is any object with faster-whisper's ``transcribe`` interface
    (accepts a float32 numpy array and returns ``(segment_iterator, info)``),
    which keeps the worker unit-testable with a fake model.

    Duplicate suppression across boundary overlap: segments starting inside
    the overlap region that fall before the previous chunk's end are skipped.
    """

    def __init__(
        self,
        model,
        log: RawTranscriptLog,
        language: str | None = None,
        overlap_seconds: float = 0.0,
        vad_filter: bool = True,
    ) -> None:
        self.model = model
        self.log = log
        self.language = language
        self.overlap_seconds = overlap_seconds
        self.vad_filter = vad_filter
        last_chunk_index, self._last_end = resume_from_log(log.path)
        self._resume_chunk_index = last_chunk_index

    def transcribe_chunk(self, chunk: AudioChunk) -> list[TranscriptSegment]:
        """Transcribe one chunk; skip chunks fully covered by an existing log."""
        if chunk.index <= self._resume_chunk_index:
            return []  # already transcribed before a resume

        audio = np.asarray(chunk.samples, dtype=np.float32)
        segments_iter, info = self.model.transcribe(
            audio, language=self.language, vad_filter=self.vad_filter
        )

        out: list[TranscriptSegment] = []
        for seg in segments_iter:
            text = seg.text.strip()
            if not text:
                continue
            in_overlap = seg.start < self.overlap_seconds
            if chunk.index > 0 and in_overlap and (chunk.start_seconds + seg.start) < self._last_end:
                continue  # duplicate of the previous chunk's tail
            segment = TranscriptSegment(
                chunk_index=chunk.index,
                start_seconds=chunk.start_seconds + seg.start,
                end_seconds=chunk.start_seconds + seg.end,
                text=text,
                language=getattr(info, "language", None),
            )
            self.log.append(segment)
            out.append(segment)
        self._last_end = chunk.end_seconds
        return out