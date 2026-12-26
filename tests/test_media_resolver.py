"""Unit tests for media_resolver (video-url-ingestion, task 2.1).

yt-dlp is faked with a stub YoutubeDL that writes a small real WAV (stdlib
``wave``), so the PyAV transcode path — decode, resample 44.1 kHz stereo to
16 kHz mono, encode MP3 via bundled libmp3lame — runs for real. No network.
"""

import struct
import tempfile
import unittest
import wave
from pathlib import Path
from unittest import mock

import av
import yt_dlp

from voice_knowledge_lab.media_resolver import (
    MUSIC_TARGET,
    MediaResolutionError,
    ResolvedMedia,
    default_download_path,
    is_url,
    resolve_media_to_mp3,
    sanitize_filename,
)


def _write_wav(path: Path, seconds: float = 0.5, rate: int = 44100) -> None:
    with wave.open(str(path), "w") as w:
        w.setnchannels(2)  # stereo, to exercise the mono downmix
        w.setsampwidth(2)
        w.setframerate(rate)
        n = int(seconds * rate)
        w.writeframes(struct.pack("<" + "h" * (n * 2), *([0] * (n * 2))))


class FakeYoutubeDL:
    """Stands in for yt_dlp.YoutubeDL: 'downloads' a WAV into outtmpl."""

    downloads: list[tuple[dict, str, bool]] = []

    def __init__(self, opts):
        self.opts = opts

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def extract_info(self, url, download=True):
        type(self).downloads.append((self.opts, url, download))
        outdir = Path(self.opts["outtmpl"]).parent
        path = outdir / "source.wav"
        _write_wav(path)
        return {"title": "Fake Video: A Test", "ext": "wav", "filepath": str(path)}

    def prepare_filename(self, info):
        return info["filepath"]


class FakeFailingYoutubeDL(FakeYoutubeDL):
    def extract_info(self, url, download=True):
        raise yt_dlp.utils.DownloadError(f"UNSUPPORTED URL: {url}")


class FakeVideoOnlyYoutubeDL(FakeYoutubeDL):
    """'Downloads' an MP4 with a video stream and no audio stream."""

    def extract_info(self, url, download=True):
        outdir = Path(self.opts["outtmpl"]).parent
        path = outdir / "source.mp4"
        container = av.open(str(path), "w")
        try:
            stream = container.add_stream("mpeg4", rate=25)
            stream.width, stream.height = 64, 64
            for _ in range(3):
                frame = av.VideoFrame.from_ndarray(
                    __import__("numpy").zeros((64, 64, 3), dtype="uint8"),
                    format="rgb24",
                )
                for packet in stream.encode(frame):
                    container.mux(packet)
            for packet in stream.encode(None):
                container.mux(packet)
        finally:
            container.close()
        return {"title": "Silent Clip", "ext": "mp4", "filepath": str(path)}


class UrlDetectionTest(unittest.TestCase):
    def test_http_and_https_are_urls(self):
        self.assertTrue(is_url("http://example.com/a.mp4"))
        self.assertTrue(is_url("https://www.youtube.com/watch?v=abc"))

    def test_local_paths_are_not_urls(self):
        for value in ("audio.wav", "/data/x.mp3", "file:///tmp/a.mp3", "rtsp://x", ""):
            self.assertFalse(is_url(value), value)


class ResolveTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dest = Path(self.tmp.name) / "out" / "00_audio.mp3"

    def test_resolve_writes_16k_mono_mp3(self):
        FakeYoutubeDL.downloads = []
        with mock.patch.object(yt_dlp, "YoutubeDL", FakeYoutubeDL):
            resolved = resolve_media_to_mp3(
                "https://example.com/watch?v=1", self.dest
            )
        self.assertIsInstance(resolved, ResolvedMedia)
        self.assertEqual(resolved.path, self.dest)
        self.assertEqual(resolved.title, "Fake Video: A Test")
        # bestaudio with no ffmpeg postprocessing (no -x / --audio-format)
        self.assertEqual(FakeYoutubeDL.downloads[0][1], "https://example.com/watch?v=1")
        self.assertNotIn("postprocessors", FakeYoutubeDL.downloads[0][0])
        # The output is a real MP3 at 16 kHz mono.
        container = av.open(str(self.dest))
        try:
            stream = container.streams.audio[0]
            self.assertEqual(stream.codec_context.sample_rate, 16000)
            self.assertEqual(stream.layout.name, "mono")
        finally:
            container.close()

    def test_resolve_music_target_writes_44k_stereo_192k_mp3(self):
        # Same stereo WAV fixture as above, resolved with the download-mode target.
        FakeYoutubeDL.downloads = []
        with mock.patch.object(yt_dlp, "YoutubeDL", FakeYoutubeDL):
            resolved = resolve_media_to_mp3(
                "https://example.com/watch?v=1", self.dest, target=MUSIC_TARGET
            )
        self.assertEqual(resolved.path, self.dest)
        # The output probes as 44100 Hz, stereo, 192000 bps (download-mode-high-quality-mp3).
        container = av.open(str(self.dest))
        try:
            stream = container.streams.audio[0]
            self.assertEqual(stream.codec_context.sample_rate, 44100)
            self.assertEqual(stream.layout.name, "stereo")
            self.assertEqual(stream.codec_context.bit_rate, 192000)
        finally:
            container.close()

    def test_download_failure_names_the_url(self):
        with mock.patch.object(yt_dlp, "YoutubeDL", FakeFailingYoutubeDL):
            with self.assertRaises(MediaResolutionError) as ctx:
                resolve_media_to_mp3("https://unsupported.example/v", self.dest)
        self.assertIn("https://unsupported.example/v", str(ctx.exception))
        self.assertEqual(ctx.exception.url, "https://unsupported.example/v")
        self.assertFalse(self.dest.exists())

    def test_no_audio_stream_fails_with_url(self):
        with mock.patch.object(yt_dlp, "YoutubeDL", FakeVideoOnlyYoutubeDL):
            with self.assertRaises(MediaResolutionError) as ctx:
                resolve_media_to_mp3("https://example.com/video", self.dest)
        self.assertIn("https://example.com/video", str(ctx.exception))


class FilenameTest(unittest.TestCase):
    def test_sanitize_filename(self):
        self.assertEqual(sanitize_filename("Hello, World! / It's a test"), "Hello_World_It_s_a_test")
        self.assertEqual(sanitize_filename(""), "audio")
        self.assertEqual(sanitize_filename("???"), "audio")
        self.assertLessEqual(len(sanitize_filename("x" * 200)), 80)

    def test_default_download_path_appends_numeric_suffix_on_collision(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest_dir = Path(tmp)
            first = default_download_path(dest_dir, "My Clip")
            self.assertEqual(first.name, "My_Clip.mp3")
            first.touch()
            second = default_download_path(dest_dir, "My Clip")
            self.assertEqual(second.name, "My_Clip_1.mp3")
            second.touch()
            third = default_download_path(dest_dir, "My Clip")
            self.assertEqual(third.name, "My_Clip_2.mp3")


if __name__ == "__main__":
    unittest.main()