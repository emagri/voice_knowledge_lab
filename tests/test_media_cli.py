"""CLI-level tests for URL input, download mode and --output (task 3.2/3.3).

The resolver and the batch pipeline are faked; no network or models are
touched. Config points at temporary directories.
Download-only behavior is now exposed through ``--mode download``
(change rationalize-modes-and-target-language).
"""

import io
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

import av
import yaml

from voice_knowledge_lab import cli
from voice_knowledge_lab.media_resolver import (
    MUSIC_TARGET,
    MediaResolutionError,
    ResolvedMedia,
)
from voice_knowledge_lab.schemas import PipelineStepError

URL = "https://example.com/watch?v=1"


def fake_resolver(content=b"mp3-bytes", title="My Clip"):
    def resolve(url, destination, target=None):
        Path(destination).write_bytes(content)
        return ResolvedMedia(path=Path(destination), title=title)

    return resolve


def failing_resolver(url, destination, target=None):
    raise MediaResolutionError(url, OSError("network is down"))


def _encode_silent_mp3(path: Path, target) -> None:
    """Write a real silent MP3 at ``target`` — what the real resolver produces."""
    import numpy as np

    channels = av.AudioLayout(target.layout).nb_channels
    container = av.open(str(path), "w")
    try:
        stream = container.add_stream("libmp3lame", rate=target.sample_rate)
        stream.layout = target.layout
        if target.bit_rate is not None:
            stream.bit_rate = target.bit_rate
        pts = 0
        for _ in range(3):
            frame = av.AudioFrame.from_ndarray(
                np.zeros((channels, 1024), dtype="float32"),
                format="fltp",
                layout=target.layout,
            )
            frame.sample_rate = target.sample_rate
            frame.pts = pts
            pts += 1024
            for packet in stream.encode(frame):
                container.mux(packet)
        for packet in stream.encode(None):
            container.mux(packet)
    finally:
        container.close()


class CliMediaTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.runs_dir = Path(self.tmp.name) / "runs"
        self.downloads_dir = Path(self.tmp.name) / "downloads"
        cfg = {
            "stt": {"model_size": "tiny", "device": "cpu", "compute_type": "int8"},
            "llm": {
                "default_base_url": "http://x/v1",
                "steps": {"cleaner": {"model": "m"}, "summarizer": {"model": "m"}},
            },
            "output": {
                "runs_dir": str(self.runs_dir),
                "downloads_dir": str(self.downloads_dir),
            },
        }
        self.config_path = Path(self.tmp.name) / "pipeline.yaml"
        self.config_path.write_text(yaml.safe_dump(cfg), encoding="utf-8")

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch("sys.argv", ["voice-knowledge-lab", "--config", str(self.config_path), *argv]):
            with redirect_stdout(out), redirect_stderr(err):
                try:
                    cli.main()
                    code = 0
                except SystemExit as exc:
                    code = exc.code if isinstance(exc.code, int) else 1
        return code, out.getvalue(), err.getvalue()

    def test_download_only_saves_title_named_mp3(self):
        with mock.patch.object(cli, "resolve_media_to_mp3", fake_resolver()):
            code, out, _ = self.run_cli(URL, "--mode", "download")
        self.assertEqual(code, 0)
        saved = self.downloads_dir / "My_Clip.mp3"
        self.assertTrue(saved.exists())
        self.assertEqual(saved.read_bytes(), b"mp3-bytes")
        self.assertIn(str(saved), out)
        # No run directory and no pipeline steps: runs_dir was never created.
        self.assertFalse(self.runs_dir.exists())

    def test_download_mode_resolves_at_music_target(self):
        # The fake resolver honours the requested target by encoding a real
        # silent MP3, so probing the saved file verifies the CLI wiring: if
        # download mode regressed to SPEECH_TARGET, the probe below fails.
        seen = {}

        def resolve(url, destination, target=None):
            seen["target"] = target
            _encode_silent_mp3(Path(destination), target)
            return ResolvedMedia(path=Path(destination), title="My Clip")

        with mock.patch.object(cli, "resolve_media_to_mp3", resolve):
            code, _, _ = self.run_cli(URL, "--mode", "download")
        self.assertEqual(code, 0)
        self.assertEqual(seen["target"], MUSIC_TARGET)
        saved = self.downloads_dir / "My_Clip.mp3"
        container = av.open(str(saved))
        try:
            stream = container.streams.audio[0]
            self.assertEqual(stream.codec_context.sample_rate, 44100)
            self.assertEqual(stream.layout.name, "stereo")
            self.assertEqual(stream.codec_context.bit_rate, 192000)
        finally:
            container.close()

    def test_download_only_collision_gets_numeric_suffix(self):
        self.downloads_dir.mkdir(parents=True)
        (self.downloads_dir / "My_Clip.mp3").write_bytes(b"old")
        with mock.patch.object(cli, "resolve_media_to_mp3", fake_resolver(content=b"new")):
            code, _, _ = self.run_cli(URL, "--mode", "download")
        self.assertEqual(code, 0)
        self.assertEqual((self.downloads_dir / "My_Clip_1.mp3").read_bytes(), b"new")

    def test_download_only_output_override(self):
        target = Path(self.tmp.name) / "elsewhere" / "song.mp3"
        with mock.patch.object(cli, "resolve_media_to_mp3", fake_resolver()):
            code, out, _ = self.run_cli(URL, "--mode", "download", "--output", str(target))
        self.assertEqual(code, 0)
        self.assertTrue(target.exists())
        self.assertIn(str(target), out)

    def test_download_with_local_file_is_rejected(self):
        resolver = mock.Mock()
        with mock.patch.object(cli, "resolve_media_to_mp3", resolver):
            code, _, err = self.run_cli("some_local_file.mp3", "--mode", "download")
        self.assertEqual(code, 2)
        self.assertIn("--mode download applies to URL inputs only", err)
        resolver.assert_not_called()

    def test_output_outside_download_mode_is_rejected(self):
        code, _, err = self.run_cli(URL, "--output", "/tmp/x.mp3")
        self.assertEqual(code, 2)
        self.assertIn("--output does not apply to --mode batch", err)

    def test_download_only_failure_exits_nonzero(self):
        with mock.patch.object(cli, "resolve_media_to_mp3", failing_resolver):
            code, _, err = self.run_cli(URL, "--mode", "download")
        self.assertEqual(code, 1)
        self.assertIn(URL, err)
        self.assertIn("network is down", err)

    def test_pipeline_url_failure_reports_url_and_keeps_run_dir(self):
        error = PipelineStepError(
            "media_resolver",
            run_dir=self.runs_dir / "20250101_000000",
            cause=MediaResolutionError(URL, OSError("unsupported site")),
        )
        error.run_dir.mkdir(parents=True)
        with mock.patch.object(cli, "run_first_three_steps", side_effect=error):
            code, _, err = self.run_cli(URL)
        self.assertEqual(code, 1)
        self.assertIn("media_resolver", err)
        self.assertIn(URL, err)
        self.assertIn("unsupported site", err)
        self.assertIn(str(error.run_dir), err)
        self.assertTrue(error.run_dir.exists())


if __name__ == "__main__":
    unittest.main()