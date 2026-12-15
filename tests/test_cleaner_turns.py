"""Unit tests for turn-aware cleaning (cleaner.clean_turns).

Change add-speaker-turns-to-batch-pipeline, tasks 7.2-7.4: the cleaner sends
numbered turn groups, parses a JSON array back, and repairs a short or
mis-ordered response against the input by index. Attribution (speaker, start
time) is carried by the pipeline and never asked of the model; a failed chunk
is annotated with its index.
"""

import json
import re
import unittest

from voice_knowledge_lab.cleaner import (
    TranscriptCleaner,
    build_turn_prompts,
    parse_json_array,
    recover_numbered_echo,
    repair_against_input,
)
from voice_knowledge_lab.schemas import Turn


def make_turn(index: int, text: str, speaker: str = "SPEAKER_00") -> Turn:
    return Turn(
        index=index,
        start_seconds=float(index) * 60.0,
        end_seconds=float(index) * 60.0 + 10.0,
        speaker=speaker,
        text=text,
    )


class CountingClient:
    """Fake LLM client: counts calls, replays preset responses in order."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def chat(self, step_name, model, system_prompt, user_prompt, temperature=0.2):
        self.calls.append(user_prompt)
        content = self.responses.pop(0) if self.responses else "[]"
        from voice_knowledge_lab.schemas import StepResult

        return StepResult(step_name=step_name, content=content, elapsed_seconds=0.01)


class FailingClient:
    def __init__(self, fail_on_call: int):
        self.fail_on_call = fail_on_call
        self.calls = 0

    def chat(self, step_name, model, system_prompt, user_prompt, temperature=0.2):
        if self.calls == self.fail_on_call:
            raise RuntimeError("server exploded")
        self.calls += 1
        from voice_knowledge_lab.schemas import StepResult

        return StepResult(step_name=step_name, content="[]", elapsed_seconds=0.01)


def numbered_turn_count(user_prompt: str) -> int:
    return len(re.findall(r"^\[\d+\] ", user_prompt, flags=re.MULTILINE))


class TestParseHelpers(unittest.TestCase):
    def test_parse_plain_array(self):
        self.assertEqual(parse_json_array('["a", "b"]'), ["a", "b"])

    def test_parse_fenced_array(self):
        self.assertEqual(parse_json_array('```json\n["a"]\n```'), ["a"])

    def test_parse_array_inside_prose(self):
        self.assertEqual(parse_json_array('Sure! Here you go: ["a", "b"] hope that helps'), ["a", "b"])

    def test_parse_non_json_returns_none(self):
        self.assertIsNone(parse_json_array("sorry, I cannot do this"))
        self.assertIsNone(parse_json_array('{"a": 1}'))

    def test_parse_numeric_array_returns_none(self):
        # Change fix-cleaned-turn-parsing-and-diarization-env: the model
        # echoing the prompt numbering as "[0]" must not be coerced into
        # ["0"] (the 20261215_090102 failure).
        self.assertIsNone(parse_json_array("[0]"))
        self.assertIsNone(parse_json_array('[0, "clean text"]'))
        self.assertIsNone(parse_json_array("[1, 2]"))

    def test_parse_numeric_looking_string_is_accepted(self):
        # "0" as a JSON *string* is a string item; the string-only rule
        # accepts it (the repair-layer plausibility guard rejects it later).
        self.assertEqual(parse_json_array('["0"]'), ["0"])

    def test_repair_short_array_keeps_raw_text(self):
        chunk = [make_turn(0, "raw zero"), make_turn(1, "raw one")]
        texts, rejected = repair_against_input(chunk, ["clean zero"])
        self.assertEqual(texts, ["clean zero", "raw one"])
        self.assertEqual(rejected, 0)

    def test_repair_extra_entries_ignored(self):
        chunk = [make_turn(0, "raw zero")]
        texts, rejected = repair_against_input(chunk, ["clean zero", "extra"])
        self.assertEqual(texts, ["clean zero"])
        self.assertEqual(rejected, 0)

    def test_repair_none_keeps_all_raw(self):
        chunk = [make_turn(0, "raw"), make_turn(1, "raw2")]
        texts, rejected = repair_against_input(chunk, None)
        self.assertEqual(texts, ["raw", "raw2"])
        self.assertEqual(rejected, 0)


class TestPlausibilityGuard(unittest.TestCase):
    """Change fix-cleaned-turn-parsing-and-diarization-env, task 1.2."""

    def test_numeric_only_candidate_rejected_on_long_turn(self):
        raw = "x" * 500
        texts, rejected = repair_against_input([make_turn(0, raw)], ["0"])
        self.assertEqual(texts, [raw])
        self.assertEqual(rejected, 1)

    def test_drastically_short_candidate_on_long_turn_rejected(self):
        raw = "y" * 1000  # threshold: max(20, 10% * 1000) = 100 chars
        texts, rejected = repair_against_input([make_turn(0, raw)], ["ok"])
        self.assertEqual(texts, [raw])
        self.assertEqual(rejected, 1)

    def test_ratio_boundary(self):
        raw = "z" * 1000
        _, rejected = repair_against_input([make_turn(0, raw)], ["w" * 99])
        self.assertEqual(rejected, 1)
        texts, rejected = repair_against_input([make_turn(0, raw)], ["w" * 100])
        self.assertEqual(rejected, 0)
        self.assertEqual(texts[0], "w" * 100)

    def test_legitimately_short_result_on_short_turn_accepted(self):
        texts, rejected = repair_against_input([make_turn(0, "um yes")], ["Yes."])
        self.assertEqual(texts, ["Yes."])
        self.assertEqual(rejected, 0)

    def test_numeric_candidate_on_short_turn_rejected_too(self):
        # Numeric-only is rejected regardless of raw length.
        texts, rejected = repair_against_input([make_turn(0, "um yes")], ["42"])
        self.assertEqual(texts, ["um yes"])
        self.assertEqual(rejected, 1)


class TestNumberedEchoRecovery(unittest.TestCase):
    """Change fix-cleaned-turn-parsing-and-diarization-env, task 1.3."""

    def _cleaner(self, client):
        return TranscriptCleaner(client=client, model="m", max_chunk_tokens=2000)

    def test_well_formed_echo_is_recovered(self):
        self.assertEqual(
            recover_numbered_echo('[0] Hello.\n[1] World.', 2),
            ["Hello.", "World."],
        )

    def test_wrong_order_falls_back(self):
        self.assertIsNone(recover_numbered_echo("[1] one\n[0] zero", 2))

    def test_missing_marker_falls_back(self):
        # Partial structure: only [0] present for a two-turn group.
        self.assertIsNone(recover_numbered_echo("[0] zero", 2))

    def test_extra_marker_falls_back(self):
        self.assertIsNone(recover_numbered_echo("[0] a\n[1] b\n[2] c", 2))

    def test_empty_piece_falls_back(self):
        self.assertIsNone(recover_numbered_echo("[0] \n[1] b", 2))

    def test_no_markers_falls_back(self):
        self.assertIsNone(recover_numbered_echo("just prose", 1))

    def test_echo_salvaged_through_clean_turns(self):
        # The 20261215_090102 failure mode: the model echoes "[0] <cleaned>"
        # instead of returning a JSON array. The work must be salvaged.
        turns = [make_turn(0, "um hello there"), make_turn(1, "uh second part")]
        client = CountingClient(["[0] Hello there.\n[1] Second part."])
        result = self._cleaner(client).clean_turns(turns)
        self.assertEqual([t.text for t in result.turns], ["Hello there.", "Second part."])
        self.assertEqual(result.metadata["unparseable_chunks"], 0)
        self.assertEqual(result.metadata["implausible_cleaned_turns"], 0)

    def test_inconsistent_echo_falls_back_with_flag(self):
        turns = [make_turn(0, "raw zero"), make_turn(1, "raw one")]
        client = CountingClient(["[1] one\n[0] zero"])  # mis-ordered markers
        result = self._cleaner(client).clean_turns(turns)
        self.assertEqual([t.text for t in result.turns], ["raw zero", "raw one"])
        self.assertEqual(result.metadata["unparseable_chunks"], 1)

    def test_implausible_string_flagged_in_metadata(self):
        # A numeric-string cleaning result ("0") on a long turn is rejected
        # by the plausibility guard and flagged in the step metadata.
        turns = [make_turn(0, "x" * 500)]
        client = CountingClient([json.dumps(["0"])])
        result = self._cleaner(client).clean_turns(turns)
        self.assertEqual(result.turns[0].text, "x" * 500)
        self.assertEqual(result.metadata["implausible_cleaned_turns"], 1)

    def test_steps_key_carries_cleaner_metadata(self):
        # The pipeline copies clean_res.metadata into run_summary's steps.
        from voice_knowledge_lab.schemas import PipelineRunOutput

        output = PipelineRunOutput(
            audio_path="fake.wav",
            summary="s",
            timings_seconds={"stt": 0.0},
            steps={"cleaner": {"chunks": 1, "implausible_cleaned_turns": 0}},
        )
        self.assertEqual(output.steps["cleaner"]["implausible_cleaned_turns"], 0)


class TestCleanTurns(unittest.TestCase):
    def _cleaner(self, client):
        return TranscriptCleaner(client=client, model="m", max_chunk_tokens=2000)

    def test_happy_path(self):
        turns = [make_turn(0, "um hello world"), make_turn(1, "uh second part")]
        client = CountingClient(
            [json.dumps(["Hello world.", "Second part."])]
        )
        result = self._cleaner(client).clean_turns(turns)
        self.assertEqual(len(result.turns), 2)
        self.assertEqual(result.turns[0].text, "Hello world.")
        self.assertEqual(result.turns[1].text, "Second part.")
        self.assertEqual(len(client.calls), 1)  # both turns fit one call
        self.assertEqual(result.metadata["chunks"], 1)

    def test_truncated_array_repaired_by_index(self):
        turns = [make_turn(i, f"raw {i}") for i in range(3)]
        client = CountingClient([json.dumps(["clean 0", "clean 1"])])
        result = self._cleaner(client).clean_turns(turns)
        self.assertEqual(len(result.turns), 3)
        self.assertEqual(result.turns[0].text, "clean 0")
        self.assertEqual(result.turns[1].text, "clean 1")
        self.assertEqual(result.turns[2].text, "raw 2")  # repaired with raw text
        self.assertEqual(result.metadata["implausible_cleaned_turns"], 0)

    def test_non_json_response_keeps_raw_text_without_error(self):
        turns = [make_turn(0, "raw text"), make_turn(1, "more raw")]
        client = CountingClient(["I refuse to answer in JSON."])
        result = self._cleaner(client).clean_turns(turns)
        self.assertEqual(len(result.turns), 2)
        self.assertEqual(result.turns[0].text, "raw text")
        self.assertEqual(result.turns[1].text, "more raw")
        self.assertEqual(result.metadata["unparseable_chunks"], 1)

    def test_attribution_preserved(self):
        # Task 7.3: speaker and start time survive cleaning; count unchanged.
        turns = [
            make_turn(0, "first", speaker="SPEAKER_A"),
            make_turn(1, "second", speaker="SPEAKER_B"),
        ]
        client = CountingClient([json.dumps(["cleaned first", "cleaned second"])])
        result = self._cleaner(client).clean_turns(turns)
        self.assertEqual(len(result.turns), len(turns))
        for raw, cleaned in zip(turns, result.turns):
            self.assertEqual(cleaned.speaker, raw.speaker)
            self.assertAlmostEqual(cleaned.start_seconds, raw.start_seconds)
            self.assertAlmostEqual(cleaned.end_seconds, raw.end_seconds)

    def test_multiple_chunks_one_call_each(self):
        # Tiny budget forces one turn per call.
        turns = [make_turn(i, f"utterance number {i}") for i in range(3)]
        client = CountingClient(
            [json.dumps([f"clean {i}"]) for i in range(3)]
        )
        cleaner = TranscriptCleaner(client=client, model="m", max_chunk_tokens=1)
        result = cleaner.clean_turns(turns)
        self.assertEqual(len(client.calls), 3)
        self.assertEqual(result.metadata["chunks"], 3)
        self.assertEqual([t.text for t in result.turns], ["clean 0", "clean 1", "clean 2"])

    def test_numbered_prompt_contains_every_turn(self):
        turns = [make_turn(0, "alpha"), make_turn(1, "beta")]
        client = CountingClient([json.dumps(["A", "B"])])
        self._cleaner(client).clean_turns(turns)
        self.assertEqual(numbered_turn_count(client.calls[0]), 2)
        self.assertIn("[0] alpha", client.calls[0])
        self.assertIn("[1] beta", client.calls[0])

    def test_failure_annotates_chunk_index(self):
        # Task 7.4 (unit part): a failing chunk is annotated for the pipeline.
        # Text long enough that the 1-token budget gives one turn per chunk.
        turns = [make_turn(i, f"utterance number {i} with some words") for i in range(4)]
        client = FailingClient(fail_on_call=1)
        cleaner = TranscriptCleaner(client=client, model="m", max_chunk_tokens=1)
        with self.assertRaises(RuntimeError) as ctx:
            cleaner.clean_turns(turns)
        self.assertEqual(ctx.exception.chunk_index, 1)
        self.assertEqual(ctx.exception.step_name, "cleaner")


if __name__ == "__main__":
    unittest.main()