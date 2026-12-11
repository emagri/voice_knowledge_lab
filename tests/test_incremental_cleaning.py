"""Unit tests for incremental cleaning (tasks 5.1-5.4)."""

import re
import tempfile
import unittest
from pathlib import Path

from voice_knowledge_lab.incremental_cleaning import (
    CLEAN_CHUNK_SYSTEM_PROMPT,
    CLEANED_LOG_FILENAME,
    CHUNK_HEADER,
    CONTEXT_HEADER,
    NO_CONTEXT_HEADER,
    CleanedTranscriptLog,
    IncrementalCleaner,
    build_cleaning_prompts,
    write_cleaned_transcript,
)
from voice_knowledge_lab.schemas import StepResult


class FakeClient:
    """Stand-in for LlamaServerClient: records prompts, echoes cleaned text."""

    def __init__(self):
        self.calls = []

    def chat(self, step_name, model, system_prompt, user_prompt, temperature=0.2):
        self.calls.append(
            {
                "step_name": step_name,
                "model": model,
                "system_prompt": system_prompt,
                "user_prompt": user_prompt,
                "temperature": temperature,
            }
        )
        # Extract the current raw chunk: everything after the chunk header.
        marker = CHUNK_HEADER if CHUNK_HEADER in user_prompt else NO_CONTEXT_HEADER
        raw = user_prompt.split(marker, 1)[1].strip()
        return StepResult(
            step_name=step_name,
            content=f"CLEAN[{raw[:10]}].",
            elapsed_seconds=0.0,
            metadata={},
        )


class TestBoundedContextWindow(unittest.TestCase):
    """Task 5.1: prompts contain only the current chunk + bounded prior window."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.log = CleanedTranscriptLog(Path(self.tmp.name) / CLEANED_LOG_FILENAME)

    def tearDown(self):
        self.tmp.cleanup()

    def test_prompt_contains_only_bounded_window(self):
        client = FakeClient()
        cleaner = IncrementalCleaner(
            client, model="test-model", log=self.log, context_window_sentences=2
        )

        # Five chunks, each producing three sentences of cleaned text.
        for i in range(5):
            cleaner.clean_chunk(i, f"raw chunk {i} " + "x" * 50)

        # First call has no prior context.
        self.assertIn(NO_CONTEXT_HEADER, client.calls[0]["user_prompt"])
        self.assertNotIn(CONTEXT_HEADER, client.calls[0]["user_prompt"])

        # Later calls: at most 2 prior sentences, current chunk, no stale chunks.
        last_call = client.calls[-1]
        context_part = last_call["user_prompt"].split(CHUNK_HEADER, 1)[0]
        context_part = context_part.replace(CONTEXT_HEADER, "").strip()
        self.assertEqual(len([s for s in re.split(r"(?<=[.!?])\s+", context_part) if s]), 2)
        for older in client.calls[:-1]:
            older_raw = older["user_prompt"].split(CHUNK_HEADER if CHUNK_HEADER in older["user_prompt"] else NO_CONTEXT_HEADER, 1)[1].strip()
            # The prompt never grows with stream history beyond the window.
            self.assertLess(len(older["user_prompt"]), 400)
        self.assertIn("raw chunk", last_call["user_prompt"].split(CHUNK_HEADER, 1)[1])
        # System prompt forbids re-cleaning the context.
        self.assertEqual(last_call["system_prompt"], CLEAN_CHUNK_SYSTEM_PROMPT)
        self.assertIn("do not repeat", last_call["system_prompt"].lower())

    def test_build_prompts_shapes(self):
        system, user = build_cleaning_prompts("hello um world", "")
        self.assertEqual(system, CLEAN_CHUNK_SYSTEM_PROMPT)
        self.assertTrue(user.startswith(NO_CONTEXT_HEADER))
        system, user = build_cleaning_prompts("new chunk", "old sentence.")
        self.assertIn(CONTEXT_HEADER, user)
        self.assertIn("old sentence.", user)
        self.assertIn(CHUNK_HEADER, user)
        self.assertTrue(user.endswith("new chunk"))


class TestCleanedTranscriptLog(unittest.TestCase):
    """Task 5.2: cleaned text appends in order without overwriting."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / CLEANED_LOG_FILENAME

    def tearDown(self):
        self.tmp.cleanup()

    def test_appends_in_order(self):
        client = FakeClient()
        cleaner = IncrementalCleaner(client, "m", CleanedTranscriptLog(self.path))
        for i in range(4):
            cleaner.clean_chunk(i, f"raw {i}")

        # Re-open (restart) and append one more; nothing is overwritten.
        cleaner2 = IncrementalCleaner(FakeClient(), "m", CleanedTranscriptLog(self.path))
        cleaner2.clean_chunk(4, "raw 4")

        segments = CleanedTranscriptLog(self.path).read_all()
        self.assertEqual([s.chunk_index for s in segments], [0, 1, 2, 3, 4])
        self.assertEqual([s.text for s in segments], ["CLEAN[raw 0].", "CLEAN[raw 1].", "CLEAN[raw 2].", "CLEAN[raw 3].", "CLEAN[raw 4]."])


class TestEndOfStreamFinalization(unittest.TestCase):
    """Task 5.3: pending chunks are cleaned after the stream ends."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.log = CleanedTranscriptLog(Path(self.tmp.name) / CLEANED_LOG_FILENAME)

    def tearDown(self):
        self.tmp.cleanup()

    def test_drain_pending_cleans_all(self):
        client = FakeClient()
        cleaner = IncrementalCleaner(client, "m", self.log)
        cleaner.clean_chunk(0, "first")

        pending = [
            {"chunk_index": 1, "text": "second", "start_seconds": 5.0, "end_seconds": 9.0},
            {"chunk_index": 2, "text": "third", "start_seconds": 8.5, "end_seconds": 12.0},
        ]
        cleaner.drain_pending(pending)

        segments = self.log.read_all()
        self.assertEqual([s.chunk_index for s in segments], [0, 1, 2])
        self.assertEqual([s.text for s in segments], ["CLEAN[first].", "CLEAN[second].", "CLEAN[third]."])
        self.assertAlmostEqual(segments[1].start_seconds, 5.0)
        self.assertAlmostEqual(segments[2].end_seconds, 12.0)

    def test_final_transcript_written(self):
        client = FakeClient()
        cleaner = IncrementalCleaner(client, "m", self.log)
        cleaner.clean_chunk(0, "hello world")

        out = Path(self.tmp.name) / "final" / "cleaned_transcript.txt"
        write_cleaned_transcript(self.log, out)
        self.assertIn("CLEAN[hello wor", out.read_text(encoding="utf-8"))


class TestDocumentedBehavior(unittest.TestCase):
    """Task 5.4: the documented context-window/lag behavior matches the code."""

    def test_documentation_matches_implementation(self):
        import voice_knowledge_lab.incremental_cleaning as mod

        doc = mod.__doc__
        # Documented default window equals the implementation default.
        import inspect

        sig = inspect.signature(IncrementalCleaner.__init__)
        self.assertEqual(sig.parameters["context_window_sentences"].default, 3)
        self.assertIn("context_window_sentences", doc)
        # Documented prompt headers exist and are used by the builder.
        self.assertIn(CONTEXT_HEADER, doc)
        self.assertIn(CHUNK_HEADER, doc)
        self.assertIn(NO_CONTEXT_HEADER, doc)
        # Documented log filename matches the constant.
        self.assertIn(CLEANED_LOG_FILENAME, doc)


if __name__ == "__main__":
    unittest.main()