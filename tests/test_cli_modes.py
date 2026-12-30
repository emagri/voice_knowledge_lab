"""CLI mode-table tests (change rationalize-modes-and-target-language, task 1.2).

Covers each mode's accepted and rejected option/input combinations at the
argv level: the pipelines and the media resolver are faked, so no model
calls or network are touched.
"""

import io
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

import yaml

from voice_knowledge_lab import cli
from voice_knowledge_lab.media_resolver import ResolvedMedia

URL = "https://example.com/watch?v=1"


def fake_resolver(content=b"mp3-bytes", title="My Clip"):
    def resolve(url, destination, target=None):
        Path(destination).write_bytes(content)
        return ResolvedMedia(path=Path(destination), title=title)

    return resolve


class CliModeTest(unittest.TestCase):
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
        with mock.patch(
            "sys.argv", ["voice-knowledge-lab", "--config", str(self.config_path), *argv]
        ):
            with redirect_stdout(out), redirect_stderr(err):
                try:
                    cli.main()
                    code = 0
                except SystemExit as exc:
                    code = exc.code if isinstance(exc.code, int) else 1
        return code, out.getvalue(), err.getvalue()


class TestBatchMode(CliModeTest):
    def test_input_with_all_batch_options_accepted(self):
        with mock.patch.object(
            cli, "run_first_three_steps", return_value=(mock.Mock(), Path("d"))
        ) as run_batch:
            code, _, _ = self.run_cli(
                "in.wav", "--mode", "batch", "--language", "it",
                "--roster", "roster.json", "--target-language", "en",
            )
        self.assertEqual(code, 0)
        run_batch.assert_called_once_with(
            audio_path="in.wav",
            config_path=str(self.config_path),
            language="it",
            roster_path="roster.json",
            target_language="en",
            stt_engine=None,
            diarization=None,
        )

    def test_mode_is_default_batch(self):
        with mock.patch.object(
            cli, "run_first_three_steps", return_value=(mock.Mock(), Path("d"))
        ) as run_batch:
            code, _, _ = self.run_cli("in.wav")
        self.assertEqual(code, 0)
        self.assertEqual(run_batch.call_args.kwargs["target_language"], None)

    def test_missing_input_rejected(self):
        with mock.patch.object(cli, "run_first_three_steps") as run_batch:
            code, _, err = self.run_cli("--mode", "batch")
        self.assertEqual(code, 2)
        self.assertIn("required", err)
        run_batch.assert_not_called()

    def test_output_rejected(self):
        with mock.patch.object(cli, "run_first_three_steps") as run_batch:
            code, _, err = self.run_cli("in.wav", "--output", "/tmp/x.mp3")
        self.assertEqual(code, 2)
        self.assertIn("--output does not apply to --mode batch", err)
        run_batch.assert_not_called()


class TestStreamMode(CliModeTest):
    def test_no_input_with_language_accepted(self):
        with mock.patch.object(
            cli, "run_streaming_pipeline", return_value=(Path("d"), {"lag": {}})
        ) as run_stream:
            code, _, _ = self.run_cli("--mode", "stream", "--language", "it")
        self.assertEqual(code, 0)
        run_stream.assert_called_once_with(config_path=str(self.config_path), language="it")

    def test_input_rejected(self):
        with mock.patch.object(cli, "run_streaming_pipeline") as run_stream:
            code, _, err = self.run_cli("in.wav", "--mode", "stream")
        self.assertEqual(code, 2)
        self.assertIn("takes no input", err)
        run_stream.assert_not_called()

    def test_roster_rejected(self):
        code, _, err = self.run_cli("--mode", "stream", "--roster", "roster.json")
        self.assertEqual(code, 2)
        self.assertIn("--roster does not apply to --mode stream", err)

    def test_target_language_rejected(self):
        code, _, err = self.run_cli("--mode", "stream", "--target-language", "it")
        self.assertEqual(code, 2)
        self.assertIn("--target-language does not apply to --mode stream", err)

    def test_output_rejected(self):
        code, _, err = self.run_cli("--mode", "stream", "--output", "/tmp/x.mp3")
        self.assertEqual(code, 2)
        self.assertIn("--output does not apply to --mode stream", err)


class TestDownloadMode(CliModeTest):
    def test_url_accepted(self):
        with mock.patch.object(cli, "resolve_media_to_mp3", fake_resolver()):
            code, out, _ = self.run_cli(URL, "--mode", "download")
        self.assertEqual(code, 0)
        self.assertTrue((self.downloads_dir / "My_Clip.mp3").exists())
        self.assertFalse(self.runs_dir.exists())

    def test_output_override_accepted(self):
        target = Path(self.tmp.name) / "elsewhere" / "song.mp3"
        with mock.patch.object(cli, "resolve_media_to_mp3", fake_resolver()):
            code, _, _ = self.run_cli(URL, "--mode", "download", "--output", str(target))
        self.assertEqual(code, 0)
        self.assertTrue(target.exists())

    def test_local_file_rejected(self):
        with mock.patch.object(cli, "resolve_media_to_mp3") as resolve:
            code, _, err = self.run_cli("some_local_file.mp3", "--mode", "download")
        self.assertEqual(code, 2)
        self.assertIn("URL inputs only", err)
        resolve.assert_not_called()

    def test_missing_input_rejected(self):
        code, _, err = self.run_cli("--mode", "download")
        self.assertEqual(code, 2)
        self.assertIn("requires a URL input", err)

    def test_language_rejected(self):
        code, _, err = self.run_cli(URL, "--mode", "download", "--language", "it")
        self.assertEqual(code, 2)
        self.assertIn("--language does not apply to --mode download", err)

    def test_roster_rejected(self):
        code, _, err = self.run_cli(URL, "--mode", "download", "--roster", "roster.json")
        self.assertEqual(code, 2)
        self.assertIn("--roster does not apply to --mode download", err)

    def test_target_language_rejected(self):
        code, _, err = self.run_cli(URL, "--mode", "download", "--target-language", "it")
        self.assertEqual(code, 2)
        self.assertIn("--target-language does not apply to --mode download", err)


class TestDiarizationFlag(CliModeTest):
    """--diarization on/off (change add-frontend-launch-status-ux): accepted
    in batch mode and threaded to the pipeline; rejected elsewhere."""

    def test_batch_accepts_and_threads_flag(self):
        with mock.patch.object(
            cli, "run_first_three_steps", return_value=(mock.Mock(), Path("d"))
        ) as run_batch:
            code, _, _ = self.run_cli("in.wav", "--diarization", "off")
        self.assertEqual(code, 0)
        self.assertEqual(run_batch.call_args.kwargs["diarization"], "off")

    def test_invalid_value_rejected(self):
        code, _, err = self.run_cli("in.wav", "--diarization", "maybe")
        self.assertEqual(code, 2)
        self.assertIn("invalid choice", err)

    def test_stream_rejects_flag(self):
        code, _, err = self.run_cli("--mode", "stream", "--diarization", "on")
        self.assertEqual(code, 2)
        self.assertIn("--diarization does not apply to --mode stream", err)

    def test_download_rejects_flag(self):
        code, _, err = self.run_cli(URL, "--mode", "download", "--diarization", "on")
        self.assertEqual(code, 2)
        self.assertIn("--diarization does not apply to --mode download", err)


class TestModeBogus(CliModeTest):
    def test_bogus_mode_exits_nonzero(self):
        code, _, err = self.run_cli("in.wav", "--mode", "bogus")
        self.assertEqual(code, 2)
        self.assertIn("invalid choice", err)


if __name__ == "__main__":
    unittest.main()