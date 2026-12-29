"""Unit tests for the batch-path turn and roster models (schemas.py).

Change add-speaker-turns-to-batch-pipeline, task 2.1: the batch pipeline emits
turn lists, not text blobs. A turn missing its speaker must be rejected; turn
lists must survive JSON round-trips unchanged. Change generalized-text-input:
turn timings are optional (text-derived turns carry none); a missing speaker is
still rejected.
"""

import json
import unittest

from pydantic import ValidationError

from voice_knowledge_lab.schemas import (
    BatchSttResult,
    PipelineRunOutput,
    PipelineStepError,
    SpeakerAttribution,
    SpeakerRoster,
    SpeakerSpan,
    SttSegment,
    Turn,
)


def make_turn(index: int, speaker: str = "SPEAKER_00", text: str = "hello") -> Turn:
    return Turn(
        index=index,
        start_seconds=float(index) * 10.0,
        end_seconds=float(index) * 10.0 + 5.0,
        speaker=speaker,
        text=text,
    )


class TestTurnModel(unittest.TestCase):
    def test_json_round_trip_of_turn_list(self):
        turns = [make_turn(0), make_turn(1, speaker="SPEAKER_01", text="world")]
        payload = json.dumps([t.model_dump() for t in turns])
        restored = [Turn.model_validate(item) for item in json.loads(payload)]
        self.assertEqual(restored, turns)

    def test_turn_without_timings_is_valid(self):
        # Text-derived turns carry no times (generalized-text-input).
        turn = Turn.model_validate(
            {"index": 0, "speaker": "SPEAKER_00", "text": "hi"}
        )
        self.assertIsNone(turn.start_seconds)
        self.assertIsNone(turn.end_seconds)

    def test_turn_without_timings_json_round_trip(self):
        turn = Turn(index=0, speaker="SPEAKER_00", text="hi")
        restored = Turn.model_validate(json.loads(turn.model_dump_json()))
        self.assertEqual(restored, turn)
        self.assertIsNone(restored.start_seconds)
        self.assertIsNone(restored.end_seconds)

    def test_audio_shaped_turn_still_validates(self):
        turn = Turn.model_validate(
            {
                "index": 0,
                "start_seconds": 0.0,
                "end_seconds": 5.0,
                "speaker": "SPEAKER_00",
                "text": "hi",
            }
        )
        self.assertEqual(turn.start_seconds, 0.0)
        self.assertEqual(turn.end_seconds, 5.0)

    def test_turn_missing_speaker_rejected(self):
        with self.assertRaises(ValidationError):
            Turn.model_validate(
                {"index": 0, "start_seconds": 0.0, "end_seconds": 5.0, "text": "hi"}
            )

    def test_turn_empty_speaker_still_a_string(self):
        # speaker is required but any string is a valid label value
        turn = Turn(index=0, start_seconds=0.0, end_seconds=1.0, speaker="", text="x")
        self.assertEqual(turn.speaker, "")


class TestSttSegment(unittest.TestCase):
    def test_round_trip(self):
        segments = [SttSegment(start_seconds=1.5, end_seconds=4.0, text="hi there")]
        restored = [SttSegment.model_validate(s) for s in json.loads(json.dumps([s.model_dump() for s in segments]))]
        self.assertEqual(restored, segments)

    def test_batch_stt_result_round_trip(self):
        result = BatchSttResult(
            segments=[SttSegment(start_seconds=0.0, end_seconds=2.0, text="a")],
            elapsed_seconds=1.25,
            metadata={"detected_language": "en"},
        )
        restored = BatchSttResult.model_validate(json.loads(result.model_dump_json()))
        self.assertEqual(restored, result)


class TestRosterAndAttribution(unittest.TestCase):
    def test_roster_round_trip(self):
        roster = SpeakerRoster(names=["Ana", "Bea"])
        restored = SpeakerRoster.model_validate(json.loads(roster.model_dump_json()))
        self.assertEqual(restored, roster)

    def test_roster_defaults_to_empty(self):
        self.assertEqual(SpeakerRoster().names, [])

    def test_span_round_trip(self):
        spans = [SpeakerSpan(start_seconds=0.0, end_seconds=3.0, label="SPEAKER_00")]
        restored = [SpeakerSpan.model_validate(s) for s in json.loads(json.dumps([s.model_dump() for s in spans]))]
        self.assertEqual(restored, spans)

    def test_attribution_round_trip(self):
        attribution = SpeakerAttribution(
            detection_enabled=True,
            detection_status="ok",
            label_to_name={"SPEAKER_00": "Ana", "SPEAKER_01": "Bea"},
            detected_label_count=2,
        )
        restored = SpeakerAttribution.model_validate(json.loads(attribution.model_dump_json()))
        self.assertEqual(restored, attribution)

    def test_attribution_failure_reason(self):
        attribution = SpeakerAttribution(
            detection_enabled=True,
            detection_status="unavailable",
            failure_reason="missing HF token",
        )
        self.assertEqual(attribution.detection_status, "unavailable")
        self.assertEqual(attribution.failure_reason, "missing HF token")


class TestPipelineRunOutput(unittest.TestCase):
    def test_turn_grained_output_round_trip(self):
        output = PipelineRunOutput(
            audio_path="fake.wav",
            raw_turns=[make_turn(0)],
            cleaned_turns=[make_turn(0, text="Hello.")],
            summary="# Summary",
            timings_seconds={"stt": 1.0, "cleaner": 2.0, "summarizer": 3.0},
            speaker_attribution=SpeakerAttribution(
                detection_enabled=False, detection_status="disabled"
            ),
        )
        restored = PipelineRunOutput.model_validate(json.loads(output.model_dump_json()))
        self.assertEqual(restored, output)

    def test_new_field_defaults(self):
        output = PipelineRunOutput(
            audio_path="fake.wav", summary="s", timings_seconds={}
        )
        self.assertIsNone(output.stt_language)
        self.assertIsNone(json.loads(output.model_dump_json())["stt_language"])

    def test_partial_failure_summary_without_summary_text(self):
        # Failure after STT: language recorded, summary null (design D3).
        output = PipelineRunOutput(
            audio_path="fake.wav",
            summary=None,
            timings_seconds={"stt": 0.5},
            stt_engine="tinyasr",
            stt_language="it",
        )
        restored = PipelineRunOutput.model_validate(json.loads(output.model_dump_json()))
        self.assertEqual(restored, output)
        self.assertIsNone(restored.summary)
        self.assertEqual(restored.stt_language, "it")

    def test_text_blob_fields_are_gone(self):
        # The batch path no longer carries raw_transcript / cleaned_text strings.
        fields = PipelineRunOutput.model_fields
        self.assertNotIn("raw_transcript", fields)
        self.assertNotIn("cleaned_text", fields)
        self.assertIn("raw_turns", fields)
        self.assertIn("cleaned_turns", fields)


class TestPipelineStepErrorDetails(unittest.TestCase):
    def test_details_default_none_and_passthrough(self):
        err = PipelineStepError("stt")
        self.assertIsNone(err.details)

        cause = ValueError("boom")
        err = PipelineStepError(
            "stt",
            run_dir="/tmp/run",
            cause=cause,
            details={"engine": "tinyasr", "language": "it"},
        )
        self.assertEqual(err.details, {"engine": "tinyasr", "language": "it"})
        self.assertIs(err.cause, cause)
        self.assertIn("stt", str(err))


if __name__ == "__main__":
    unittest.main()