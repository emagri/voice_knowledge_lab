"""Tests for batch STT engine selection (change add-stt-engine-selection).

Covers the engine factory, the TinyASR adapter's output mapping and
language/pack resolution, the --stt-engine CLI surface (batch-only), and
the engine name recorded in run_summary.json. The tinyasr package and the
pipeline's LLM client are faked; no real models or network are touched.
"""

import argparse
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

import yaml

from voice_knowledge_lab import cli
from voice_knowledge_lab.pipeline import run_first_three_steps
from voice_knowledge_lab.schemas import (
    BatchSttResult,
    PipelineRunOutput,
    StepResult,
    SttSegment,
    WordTiming,
)
from voice_knowledge_lab.stt import (
    TinyAsrConfigError,
    TinyAsrEngine,
    TinyAsrUnavailableError,
    _tinyasr_pack_for,
    build_stt_engine,
)

FAKE_STT_CFG = {"model_size": "base", "device": "cpu", "compute_type": "int8"}

MINIMAL_CONFIG = {
    "stt": {"model_size": "tiny", "device": "cpu", "compute_type": "int8"},
    "llm": {
        "default_base_url": "http://x/v1",
        "steps": {"cleaner": {"model": "m"}, "summarizer": {"model": "m"}},
    },
    "output": {},
}


class FakeLLMClient:
    """Stands in for LlamaServerClient: every chat call echoes."""

    def __init__(self, **kwargs):
        self.kwargs = kwargs

    def chat(self, step_name, model, system_prompt, user_prompt, temperature=0.2):
        return StepResult(
            step_name=step_name,
            content=f"[{step_name}] ok",
            elapsed_seconds=0.01,
        )


class TestBuildSttEngine(unittest.TestCase):
    def test_default_is_faster_whisper(self):
        from voice_knowledge_lab.stt import SpeechToTextEngine

        engine = build_stt_engine(FAKE_STT_CFG)
        self.assertIsInstance(engine, SpeechToTextEngine)
        self.assertEqual(engine.name, "faster-whisper")

    def test_tinyasr_selected(self):
        engine = build_stt_engine({**FAKE_STT_CFG, "engine": "tinyasr"})
        self.assertIsInstance(engine, TinyAsrEngine)
        self.assertEqual(engine.name, "tinyasr")

    def test_unknown_engine_rejected(self):
        with self.assertRaises(ValueError) as ctx:
            build_stt_engine({**FAKE_STT_CFG, "engine": "vosk"})
        self.assertIn("vosk", str(ctx.exception))


class TestTinyAsrPackResolution(unittest.TestCase):
    def test_italian_stays_in_default_pack(self):
        self.assertEqual(_tinyasr_pack_for("it", "en-es-it-pt"), "en-es-it-pt")

    def test_language_outside_default_pack_selects_its_pack(self):
        self.assertEqual(_tinyasr_pack_for("fr", "en-es-it-pt"), "fr-de")

    def test_case_insensitive(self):
        self.assertEqual(_tinyasr_pack_for("IT", "en-es-it-pt"), "en-es-it-pt")

    def test_unknown_language_names_available_packs(self):
        with self.assertRaises(TinyAsrConfigError) as ctx:
            _tinyasr_pack_for("xx", "en-es-it-pt")
        self.assertIn("en-es-it-pt", str(ctx.exception))


# --- fake tinyasr package -------------------------------------------------


class _FakeWord:
    def __init__(self, text, start, end, join=False):
        self.text = text
        self.start = start
        self.end = end
        self.join = join


class _FakePiece:
    def __init__(self, words, language="it"):
        self.words = words
        self.language = language


class _FakeResult:
    def __init__(self, pieces):
        self.pieces = pieces


class _FakeModel:
    last_init_kwargs: dict = {}

    def __init__(self, model, vad=None, offline=False, threads=1):
        _FakeModel.last_init_kwargs = {
            "model": model,
            "vad": vad,
            "offline": offline,
            "threads": threads,
        }
        self.calls: list[tuple[str, str | None]] = []

    def transcribe(self, path, language=None):
        self.calls.append((path, language))
        return _FakeResult(
            [
                _FakePiece(
                    [_FakeWord("Ciao,", 0.5, 0.9), _FakeWord("mondo", 1.0, 1.6)]
                ),
                _FakePiece([_FakeWord("second", 2.0, 2.5)]),
            ]
        )


def _fake_tinyasr_module():
    fake = types.ModuleType("tinyasr")
    fake.Model = _FakeModel
    return fake


class TestTinyAsrAdapter(unittest.TestCase):
    def test_pieces_map_to_segments_and_words(self):
        with mock.patch.dict(sys.modules, {"tinyasr": _fake_tinyasr_module()}):
            engine = TinyAsrEngine({"tinyasr": {"language": "it"}})
            result = engine.transcribe("fake.wav")

        self.assertIsInstance(result, BatchSttResult)
        self.assertEqual(len(result.segments), 2)
        first = result.segments[0]
        self.assertEqual(first.text, "Ciao, mondo")
        self.assertEqual(first.start_seconds, 0.5)
        self.assertEqual(first.end_seconds, 1.6)
        self.assertEqual([w.word for w in first.words], ["Ciao,", "mondo"])
        self.assertEqual(first.words[0].start_seconds, 0.5)
        self.assertEqual(result.metadata["detected_language"], "it")

    def test_language_override_selects_pack_and_is_passed_through(self):
        with mock.patch.dict(sys.modules, {"tinyasr": _fake_tinyasr_module()}):
            engine = TinyAsrEngine({"tinyasr": {"language": "it"}})
            engine.transcribe("fake.wav", language="fr")
            self.assertEqual(_FakeModel.last_init_kwargs["model"], "fr-de")

    def test_missing_extra_raises_with_install_hint(self):
        with mock.patch.dict(sys.modules, {"tinyasr": None}):
            with self.assertRaises(TinyAsrUnavailableError) as ctx:
                TinyAsrEngine({})
        self.assertIn("--extra tinyasr", str(ctx.exception))


class TestSttEngineCliSurface(unittest.TestCase):
    def _validate(self, mode, audio, stt_engine):
        parser = argparse.ArgumentParser()
        args = argparse.Namespace(
            mode=mode,
            language=None,
            roster=None,
            target_language=None,
            stt_engine=stt_engine,
            output=None,
            audio=audio,
        )
        cli._validate_mode(parser, args)

    def test_stt_engine_rejected_in_stream_mode(self):
        with self.assertRaises(SystemExit):
            self._validate("stream", None, "tinyasr")

    def test_stt_engine_rejected_in_download_mode(self):
        with self.assertRaises(SystemExit):
            self._validate("download", "https://x/y.mp3", "tinyasr")

    def test_stt_engine_accepted_in_batch_mode(self):
        self._validate("batch", "fake.wav", "tinyasr")  # must not raise


class TestEngineRecordedInRunSummary(unittest.TestCase):
    def test_stt_engine_written_to_run_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            runs_dir = Path(tmp) / "runs"
            cfg = dict(MINIMAL_CONFIG)
            cfg["output"] = {"runs_dir": str(runs_dir)}
            config_path = Path(tmp) / "pipeline.yaml"
            config_path.write_text(yaml.safe_dump(cfg), encoding="utf-8")

            class _FakeEngine:
                name = "tinyasr"

                def transcribe(self, audio_path, language=None):
                    return BatchSttResult(
                        segments=[
                            SttSegment(
                                start_seconds=0.0,
                                end_seconds=1.0,
                                text="Ciao mondo",
                                words=[
                                    WordTiming(
                                        word="Ciao", start_seconds=0.0, end_seconds=0.4
                                    ),
                                    WordTiming(
                                        word="mondo", start_seconds=0.5, end_seconds=1.0
                                    ),
                                ],
                            )
                        ],
                        elapsed_seconds=0.01,
                        metadata={"detected_language": "it"},
                    )

            with (
                mock.patch(
                    "voice_knowledge_lab.pipeline.build_stt_engine",
                    return_value=_FakeEngine(),
                ),
                mock.patch(
                    "voice_knowledge_lab.pipeline.LlamaServerClient", FakeLLMClient
                ),
            ):
                _, run_dir = run_first_three_steps(
                    audio_path="fake.wav", config_path=str(config_path)
                )

            summary = json.loads(
                (run_dir / "run_summary.json").read_text(encoding="utf-8")
            )
            self.assertEqual(summary["stt_engine"], "tinyasr")

    def test_field_defaults_to_none_for_text_runs(self):
        out = PipelineRunOutput(
            audio_path="a.mp3", summary="s", timings_seconds={}
        )
        self.assertIsNone(out.stt_engine)
        self.assertIsNone(json.loads(out.model_dump_json())["stt_engine"])


if __name__ == "__main__":
    unittest.main()
