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

    def test_repair_short_array_keeps_raw_text(self):
        chunk = [make_turn(0, "raw zero"), make_turn(1, "raw one")]
        texts = repair_against_input(chunk, ["clean zero"])
        self.assertEqual(texts, ["clean zero", "raw one"])

    def test_repair_extra_entries_ignored(self):
        chunk = [make_turn(0, "raw zero")]
        texts = repair_against_input(chunk, ["clean zero", "extra"])
        self.assertEqual(texts, ["clean zero"])

    def test_repair_none_keeps_all_raw(self):
        chunk = [make_turn(0, "raw"), make_turn(1, "raw2")]
        self.assertEqual(repair_against_input(chunk, None), ["raw", "raw2"])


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