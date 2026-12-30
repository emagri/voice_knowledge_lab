"""Pipeline-level tests for URL input resolution (video-url-ingestion, task 3.1).

The resolver is faked: it just writes a placeholder file at the destination.
The whisper model, audio decoding, and LLM are faked like in the smoke test,
so no real models or network are touched.
"""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import yaml

from voice_knowledge_lab import pipeline as pipeline_module
from voice_knowledge_lab import stt as stt_module
from voice_knowledge_lab.media_resolver import MediaResolutionError
from voice_knowledge_lab.schemas import StepResult

MINIMAL_CONFIG = {
    "stt": {"model_size": "tiny", "device": "cpu", "compute_type": "int8"},
    "llm": {
        "default_base_url": "http://x/v1",
        "steps": {"cleaner": {"model": "m"}, "summarizer": {"model": "m"}},
    },
    "output": {},
}


class FakeSegment:
    def __init__(self, text, start, end):
        self.text = text
        self.start = start
        self.end = end


class FakeInfo:
    language = "en"
    language_probability = 0.9


class FakeWhisperModel:
    def transcribe(self, audio, language=None, vad_filter=False, word_timestamps=False):
        return iter([FakeSegment("hello world", 0.5, 2.0)]), FakeInfo()


class FakeLLMClient:
    def __init__(self, **kwargs):
        self.kwargs = kwargs

    def chat(self, step_name, model, system_prompt, user_prompt, temperature=0.2):
        return StepResult(
            step_name=step_name,
            # Contains English stopwords so the summarizer's target-language
            # check passes (change fix-stt-empty-and-summary-language).
            content=f"[{step_name}] the summary is ready",
            elapsed_seconds=0.01,
        )


def fake_resolver(writes=b"fake-mp3", failure=None):
    """Return a resolver stub that writes a placeholder file (or fails)."""
    calls = []

    def resolve(url, destination):
        calls.append((url, Path(destination)))
        if failure is not None:
            raise failure
        Path(destination).write_bytes(writes)
        from voice_knowledge_lab.media_resolver import ResolvedMedia

        return ResolvedMedia(path=Path(destination), title="Fake")

    resolve.calls = calls
    return resolve


class MediaPipelineTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        runs_dir = Path(self.tmp.name) / "runs"
        cfg = dict(MINIMAL_CONFIG)
        cfg["output"] = {"runs_dir": str(runs_dir)}
        self.config_path = Path(self.tmp.name) / "pipeline.yaml"
        self.config_path.write_text(yaml.safe_dump(cfg), encoding="utf-8")

        self.decoded_paths = []

        def fake_decode_audio(path, **kwargs):
            self.decoded_paths.append(path)
            return np.zeros(100, dtype=np.float32)

        from voice_knowledge_lab.triage import TriageResult

        patches = [
            mock.patch.object(stt_module, "WhisperModel", return_value=FakeWhisperModel()),
            mock.patch.object(stt_module, "decode_audio", side_effect=fake_decode_audio),
            mock.patch("voice_knowledge_lab.pipeline.LlamaServerClient", FakeLLMClient),
            # The fake URLs below are not real media sites: stub triage so the
            # resolver behaviour stays under test (generalized-text-input).
            mock.patch.object(
                pipeline_module,
                "triage",
                return_value=TriageResult(kind="media", tags=["input:media", "source:url"]),
            ),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def test_url_input_resolves_to_00_audio_mp3_first(self):
        resolver = fake_resolver()
        with mock.patch.object(pipeline_module, "resolve_media_to_mp3", resolver):
            result, run_dir = pipeline_module.run_first_three_steps(
                audio_path="https://example.com/watch?v=1",
                config_path=str(self.config_path),
            )

        # The resolver ran once, into <run_dir>/00_audio.mp3.
        self.assertEqual(resolver.calls, [("https://example.com/watch?v=1", run_dir / "00_audio.mp3")])
        self.assertEqual((run_dir / "00_audio.mp3").read_bytes(), b"fake-mp3")
        # STT consumed the resolved file, not the URL.
        self.assertEqual(self.decoded_paths, [run_dir / "00_audio.mp3"])
        # Run-summary metadata records the input kind and source URL.
        summary = json.loads((run_dir / "run_summary.json").read_text())
        self.assertEqual(summary["input_kind"], "url")
        self.assertEqual(summary["source_url"], "https://example.com/watch?v=1")
        self.assertEqual(summary["audio_path"], str(run_dir / "00_audio.mp3"))
        self.assertEqual(result.input_kind, "url")
        self.assertEqual(result.source_url, "https://example.com/watch?v=1")

    def test_local_file_input_is_copied_into_the_run_dir(self):
        # Change add-frontend-launch-status-ux: local media inputs are
        # copied verbatim to 00_audio<suffix> so every media run has a
        # playable artifact; the resolver never runs for local inputs.
        resolver = fake_resolver()
        input_path = Path(self.tmp.name) / "x.wav"
        input_path.write_bytes(b"RIFFfake-bytes")
        with mock.patch.object(pipeline_module, "resolve_media_to_mp3", resolver):
            result, run_dir = pipeline_module.run_first_three_steps(
                audio_path=str(input_path), config_path=str(self.config_path)
            )

        self.assertEqual(resolver.calls, [])
        copied = run_dir / "00_audio.wav"
        self.assertEqual(copied.read_bytes(), b"RIFFfake-bytes")
        # STT consumed the copy, not the original.
        self.assertEqual(self.decoded_paths, [copied])
        summary = json.loads((run_dir / "run_summary.json").read_text())
        self.assertEqual(summary["input_kind"], "file")
        self.assertIsNone(summary["source_url"])
        self.assertEqual(summary["audio_path"], str(copied))
        self.assertEqual(result.input_kind, "file")

    def test_url_resolution_failure_keeps_run_dir(self):
        from voice_knowledge_lab.schemas import PipelineStepError

        resolver = fake_resolver(failure=MediaResolutionError("https://x.test/v", OSError("boom")))
        with mock.patch.object(pipeline_module, "resolve_media_to_mp3", resolver):
            with self.assertRaises(PipelineStepError) as ctx:
                pipeline_module.run_first_three_steps(
                    audio_path="https://x.test/v", config_path=str(self.config_path)
                )
        self.assertEqual(ctx.exception.step_name, "media_resolver")
        self.assertIsNotNone(ctx.exception.run_dir)
        self.assertTrue(ctx.exception.run_dir.exists())


if __name__ == "__main__":
    unittest.main()