"""Resolve remote media URLs to a local MP3.

Batch input can be an ``http(s)`` URL (e.g. a YouTube video). The resolver
fetches the platform's *native* audio stream with yt-dlp — no postprocessing,
so no system ffmpeg is needed — then decodes it with PyAV, resamples to the
call site's :class:`AudioTarget` (16 kHz mono for the pipeline, 44.1 kHz
stereo at 192 kbps for download mode), and encodes MP3 via the bundled
``libmp3lame`` encoder (video-url-ingestion, download-mode-high-quality-mp3
changes). Failures (unsupported site, network error, no audio stream) are
wrapped in :class:`MediaResolutionError` naming the URL.
"""

from __future__ import annotations

import re
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple


class AudioTarget(NamedTuple):
    """Audio shape for the transcode step: sample rate, channel layout, bitrate.

    ``bit_rate=None`` leaves the encoder (LAME) to pick its default bitrate.
    """

    sample_rate: int
    layout: str
    bit_rate: int | None = None


# Speech/ASR-oriented target: the pipeline's 00_audio.mp3 feeds transcription,
# so this preserves today's 16 kHz mono output (encoder-default bitrate).
SPEECH_TARGET = AudioTarget(16000, "mono", None)
# Medium-quality retention target for --mode download: full-band stereo.
MUSIC_TARGET = AudioTarget(44100, "stereo", 192000)

MAX_TITLE_LENGTH = 80


class MediaResolutionError(RuntimeError):
    """A remote media URL could not be resolved to a local audio file."""

    def __init__(self, url: str, cause: BaseException):
        self.url = url
        self.cause = cause
        super().__init__(f"could not resolve media URL {url!r}: {cause}")


@dataclass(frozen=True)
class ResolvedMedia:
    """Result of a successful resolution: the MP3 path and media title."""

    path: Path
    title: str


def is_url(value: str | Path) -> bool:
    """True when the input looks like an http(s) URL, not a local path.

    A bare filename can never start with ``http://`` or ``https://``, so the
    scheme check is unambiguous (design decision 4).
    """
    text = str(value)
    return text.startswith(("http://", "https://"))


def sanitize_filename(title: str, max_length: int = MAX_TITLE_LENGTH) -> str:
    """Filesystem-safe stem derived from a media title; ``audio`` if empty."""
    cleaned = re.sub(r"[^\w]+", "_", title, flags=re.UNICODE)
    cleaned = cleaned.strip("_.")[:max_length].rstrip("_.")
    return cleaned or "audio"


def default_download_path(dest_dir: Path, title: str) -> Path:
    """Destination for a download-only run: sanitized title, ``_N`` on collision."""
    stem = sanitize_filename(title)
    candidate = Path(dest_dir) / f"{stem}.mp3"
    suffix = 1
    while candidate.exists():
        candidate = Path(dest_dir) / f"{stem}_{suffix}.mp3"
        suffix += 1
    return candidate


def _download_native_audio(url: str, outdir: Path) -> tuple[Path, dict]:
    """yt-dlp Python API: fetch the native bestaudio stream, no postprocessing."""
    import yt_dlp

    opts = {
        "format": "bestaudio/best",
        "outtmpl": str(Path(outdir) / "source.%(ext)s"),
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
    }
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True)
            if info is None:
                raise yt_dlp.utils.YoutubeDLError("no media info returned")
            path = Path(ydl.prepare_filename(info))
    except yt_dlp.utils.YoutubeDLError as exc:
        raise MediaResolutionError(url, exc) from exc
    return path, info


def _transcode_to_mp3(
    source: Path, destination: Path, target: AudioTarget = SPEECH_TARGET
) -> None:
    """PyAV: decode ``source``, resample to ``target``, encode MP3."""
    import av
    from av.audio.resampler import AudioResampler

    in_container = av.open(str(source))
    try:
        audio_streams = in_container.streams.audio
        if not audio_streams:
            raise ValueError("no audio stream in downloaded media")
        resampler = AudioResampler(
            format="flt", layout=target.layout, rate=target.sample_rate
        )
        out_container = av.open(str(destination), "w")
        try:
            stream = out_container.add_stream("libmp3lame", rate=target.sample_rate)
            stream.layout = target.layout
            if target.bit_rate is not None:
                stream.bit_rate = target.bit_rate

            def _flush_frames(frames):
                for frame in frames:
                    for out_packet in stream.encode(frame):
                        out_container.mux(out_packet)

            for packet in in_container.demux(audio_streams[0]):
                for frame in packet.decode():
                    _flush_frames(resampler.resample(frame))
            _flush_frames(resampler.resample(None))  # drain the resampler
            for out_packet in stream.encode(None):  # drain the encoder
                out_container.mux(out_packet)
        finally:
            out_container.close()
    finally:
        in_container.close()


def resolve_media_to_mp3(
    url: str, destination: str | Path, target: AudioTarget = SPEECH_TARGET
) -> ResolvedMedia:
    """Resolve ``url`` to an MP3 at ``target`` written at ``destination``.

    Defaults to :data:`SPEECH_TARGET` (16 kHz mono, encoder-default bitrate);
    download mode passes :data:`MUSIC_TARGET` (44.1 kHz stereo, 192 kbps).

    Raises :class:`MediaResolutionError` (naming the URL) on any failure.
    """
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="vkl_media_") as tmp:
        try:
            source, info = _download_native_audio(url, Path(tmp))
            title = str(info.get("title") or source.stem)
            _transcode_to_mp3(source, destination, target)
        except MediaResolutionError:
            raise
        except Exception as exc:  # noqa: BLE001 - wrapped with URL context
            raise MediaResolutionError(url, exc) from exc
    return ResolvedMedia(path=destination, title=title)