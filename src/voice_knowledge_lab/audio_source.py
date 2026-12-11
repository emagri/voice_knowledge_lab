"""Pluggable audio sources for the streaming pipeline.

All sources deliver a continuous stream of PCM frames as float32 mono numpy
arrays at a fixed ``sample_rate`` (default 16 kHz), through a common
:class:`AudioSource` interface. Concrete adapters:

- :class:`FileReplaySource` — replays a recorded file at real-time pace, for
  development and testing without a live stream.
- :class:`NetworkStreamSource` — opens a network stream (RTSP/RTP/HTTP and
  anything FFmpeg/``av`` supports) and decodes it to PCM.

Failures (disconnects, decode errors, unreadable inputs) are surfaced as
:class:`AudioSourceError` instead of silently stopping frame delivery.

Adding a new source
-------------------

Subclass :class:`AudioSource`, implement the three methods below, and
register the type in :func:`build_source`. Example (a silent test source):

.. code-block:: python

    import numpy as np
    from voice_knowledge_lab.audio_source import AudioSource

    class SilentSource(AudioSource):
        sample_rate = 16000

        def open(self) -> None:
            ...  # no-op

        def read_frames(self, num_frames: int) -> np.ndarray:
            # Return float32 mono PCM; an empty array means end of stream.
            return np.zeros(num_frames, dtype=np.float32)

        def close(self) -> None:
            ...

``read_frames`` contract: return up to ``num_frames`` samples (may be fewer
near end of stream); return an empty ``np.ndarray`` at end of stream; raise
:class:`AudioSourceError` on any failure. Sources are context managers.
"""

from __future__ import annotations

import abc
import time
from pathlib import Path

import av
import numpy as np

DEFAULT_SAMPLE_RATE = 16000


class AudioSourceError(RuntimeError):
    """Raised when an audio source fails (disconnect, decode error, bad input)."""


class AudioSource(abc.ABC):
    """Common interface for all audio sources.

    Implementations yield float32 mono PCM frames at ``sample_rate``.
    """

    sample_rate: int = DEFAULT_SAMPLE_RATE

    @abc.abstractmethod
    def open(self) -> None:
        """Open the source. Raises :class:`AudioSourceError` on failure."""

    @abc.abstractmethod
    def read_frames(self, num_frames: int) -> np.ndarray:
        """Read up to ``num_frames`` samples as float32 mono PCM.

        Returns an empty array at end of stream. Raises
        :class:`AudioSourceError` on disconnection or decode errors.
        """

    @abc.abstractmethod
    def close(self) -> None:
        """Release all resources."""

    def __enter__(self) -> "AudioSource":
        self.open()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()


class _AvPcmSource(AudioSource):
    """Shared av/FFmpeg decoding to float32 mono PCM at ``sample_rate``."""

    def __init__(
        self,
        location: str,
        sample_rate: int = DEFAULT_SAMPLE_RATE,
        frame_duration_seconds: float = 0.1,
    ) -> None:
        self.location = location
        self.sample_rate = sample_rate
        self.frame_duration_seconds = frame_duration_seconds
        self._container: av.container.InputContainer | None = None
        self._resampler = None
        self._buffer: list[np.ndarray] = []
        self._buffer_len = 0
        self._closed = False

    @property
    def frames_per_read(self) -> int:
        return max(1, int(self.sample_rate * self.frame_duration_seconds))

    def open(self) -> None:
        try:
            self._container = av.open(self.location)
        except OSError as exc:
            raise AudioSourceError(f"cannot open audio source {self.location!r}: {exc}") from exc
        except av.FFmpegError as exc:
            raise AudioSourceError(f"cannot open audio source {self.location!r}: {exc}") from exc

        audio_streams = self._container.streams.audio
        if not audio_streams:
            self._fail_open(f"no audio stream in {self.location!r}")
        try:
            from av.audio.resampler import AudioResampler

            self._resampler = AudioResampler(
                format="flt", layout="mono", rate=self.sample_rate
            )
        except Exception as exc:  # pragma: no cover - av import/config guard
            raise AudioSourceError(f"cannot set up audio resampler: {exc}") from exc

    def _fail_open(self, message: str) -> None:
        if self._container is not None:
            try:
                self._container.close()
            except Exception:
                pass
            self._container = None
        raise AudioSourceError(message)

    def read_frames(self, num_frames: int) -> np.ndarray:
        if self._closed:
            raise AudioSourceError("source is closed")
        if self._container is None:
            raise AudioSourceError("source is not open; call open() first")

        while self._buffer_len < num_frames:
            decoded = self._decode_chunk()
            if decoded.size == 0:
                break  # end of stream
            self._buffer.append(decoded)
            self._buffer_len += len(decoded)

        if self._buffer_len == 0:
            return np.zeros(0, dtype=np.float32)
        take = min(num_frames, self._buffer_len)
        if take == self._buffer_len:
            out = np.concatenate(self._buffer) if len(self._buffer) > 1 else self._buffer[0]
            self._buffer = []
            self._buffer_len = 0
        else:
            combined = np.concatenate(self._buffer)
            out = combined[:take]
            self._buffer = [combined[take:]]
            self._buffer_len = take
        return out

    def _decode_chunk(self) -> np.ndarray:
        """Decode available packets into one float32 mono array; b"" on EOF."""
        assert self._container is not None and self._resampler is not None
        audio_stream = self._container.streams.audio[0]
        pieces: list[np.ndarray] = []
        try:
            for packet in self._container.demux(audio_stream):
                for frame in packet.decode():
                    for resampled in self._resampler.resample(frame):
                        arr = resampled.to_ndarray()  # shape (1, n) for mono flt
                        pieces.append(np.ascontiguousarray(arr.reshape(-1), dtype=np.float32))
                    if sum(len(p) for p in pieces) >= self.frames_per_read * 4:
                        return self._join(pieces)
                if pieces:
                    # One packet drained; return what we have to keep latency low.
                    return self._join(pieces)
        except av.EOFError:
            return np.zeros(0, dtype=np.float32)  # normal end of stream
        except av.FFmpegError as exc:
            if "end of file" in str(exc).lower():
                return np.zeros(0, dtype=np.float32)  # decoder EOF signal
            raise AudioSourceError(f"decode error on {self.location!r}: {exc}") from exc
        except OSError as exc:
            raise AudioSourceError(f"stream failure on {self.location!r}: {exc}") from exc
        if not pieces:
            return np.zeros(0, dtype=np.float32)  # EOF
        return self._join(pieces)

    @staticmethod
    def _join(pieces: list[np.ndarray]) -> np.ndarray:
        return pieces[0] if len(pieces) == 1 else np.concatenate(pieces)

    def close(self) -> None:
        self._closed = True
        if self._container is not None:
            try:
                self._container.close()
            finally:
                self._container = None


class FileReplaySource(_AvPcmSource):
    """Replays a recorded audio file, emitting frames at real-time pace.

    Set ``realtime=False`` to read the file as fast as possible (useful in
    tests and batch backfills).
    """

    def __init__(
        self,
        path: str | Path,
        sample_rate: int = DEFAULT_SAMPLE_RATE,
        frame_duration_seconds: float = 0.1,
        realtime: bool = True,
    ) -> None:
        super().__init__(str(path), sample_rate, frame_duration_seconds)
        self.path = str(path)
        self.realtime = realtime
        self._pace_start: float | None = None
        self._samples_emitted = 0

    def open(self) -> None:
        p = Path(self.location)
        if not p.exists():
            raise AudioSourceError(f"file not found: {self.location!r}")
        super().open()
        self._pace_start = None
        self._samples_emitted = 0

    def read_frames(self, num_frames: int) -> np.ndarray:
        frames = super().read_frames(num_frames)
        if frames.size and self.realtime:
            if self._pace_start is None:
                self._pace_start = time.monotonic()
            self._samples_emitted += len(frames)
            target = self._pace_start + self._samples_emitted / self.sample_rate
            delay = target - time.monotonic()
            if delay > 0:
                time.sleep(delay)
        return frames


class NetworkStreamSource(_AvPcmSource):
    """Ingests a network stream and decodes it to PCM at ``sample_rate``.

    Accepts any location FFmpeg/``av`` can open (RTSP, RTP, HTTP, HLS, ...).
    Disconnects and decode errors are raised as :class:`AudioSourceError`.
    """

    def __init__(
        self,
        url: str,
        sample_rate: int = DEFAULT_SAMPLE_RATE,
        frame_duration_seconds: float = 0.1,
    ) -> None:
        super().__init__(url, sample_rate, frame_duration_seconds)
        self.url = url


def build_source(cfg: dict) -> AudioSource:
    """Build an :class:`AudioSource` from the ``source:`` config section."""
    source_type = str(cfg.get("type", "file_replay")).lower()
    sample_rate = int(cfg.get("sample_rate", DEFAULT_SAMPLE_RATE))
    frame_duration = float(cfg.get("frame_duration_seconds", 0.1))

    if source_type == "file_replay":
        path = cfg.get("path")
        if not path:
            raise AudioSourceError("source.type=file_replay requires source.path")
        return FileReplaySource(
            path=path,
            sample_rate=sample_rate,
            frame_duration_seconds=frame_duration,
            realtime=bool(cfg.get("realtime", True)),
        )
    if source_type == "network_stream":
        url = cfg.get("url")
        if not url:
            raise AudioSourceError("source.type=network_stream requires source.url")
        return NetworkStreamSource(
            url=url,
            sample_rate=sample_rate,
            frame_duration_seconds=frame_duration,
        )
    raise AudioSourceError(f"unknown source type: {source_type!r} (expected file_replay or network_stream)")