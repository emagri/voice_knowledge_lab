"""Unit tests for transcript chunking and chunked cleaning/summarizing
(change harden-batch-pipeline, tasks 2.1-2.3)."""

import unittest

from voice_knowledge_lab.cleaner import (
    CONTEXT_HEADER,
    NO_CONTEXT_HEADER,
    TranscriptCleaner,
    build_chunk_prompts,
)
from voice_knowledge_lab.schemas import StepResult
from voice_knowledge_lab.summarizer import TextSummarizer
from voice_knowledge_lab.transcript_chunker import (
    chunk_transcript,
    estimate_tokens,
    last_sentences,
    split_sentences,
)


def make_text(n_sentences: int, words_per_sentence: int = 12) -> str:
    """Long-ish text: each sentence ~ words_per_sentence words (well under budget)."""
    words = [f"w{i}" for i in range(n_sentences * words_per_sentence)]
    sentences = []
    for i in range(n_sentences):
        chunk = words[i * words_per_sentence : (i + 1) * words_per_sentence]
        sentences.append(" ".join(chunk) + ".")
    return " ".join(sentences)


class FakeClient:
    """Stand-in for LlamaServerClient: records calls, returns deterministic text."""

    def __init__(self, fail_on_call: int | None = None):
        self.calls = []
        self.fail_on_call = fail_on_call

    def chat(self, step_name, model, system_prompt, user_prompt, temperature=0.2):
        if self.fail_on_call is not None and len(self.calls) == self.fail_on_call:
            raise RuntimeError("server exploded")
        self.calls.append(
            {
                "step_name": step_name,
                "system_prompt": system_prompt,
                "user_prompt": user_prompt,
            }
        )
        return StepResult(
            step_name=step_name,
            content=f"OUT[{len(self.calls)}]",
            elapsed_seconds=0.0,
        )


class TestChunkTranscript(unittest.TestCase):
    """Task 2.1: sentence-boundary chunking."""

    def test_empty_text(self):
        self.assertEqual(chunk_transcript(""), [])
        self.assertEqual(chunk_transcript("   "), [])

    def test_short_text_single_chunk(self):
        text = "Hello there. General Kenobi."
        chunks = chunk_transcript(text, max_chunk_tokens=100)
        self.assertEqual(chunks, [text])

    def test_long_text_splits_at_sentence_boundaries(self):
        text = make_text(40)  # ~40 sentences, ~160 tokens
        chunks = chunk_transcript(text, max_chunk_tokens=50)
        self.assertGreater(len(chunks), 1)
        # No mid-sentence cuts: every chunk (except possibly the last) ends
        # with sentence-final punctuation, and all sentences are preserved.
        for chunk in chunks[:-1]:
            self.assertTrue(chunk.endswith((".", "!", "?", "…")), msg=chunk[-40:])
        all_sentences = split_sentences(text)
        recombined = [s for c in chunks for s in split_sentences(c)]
        self.assertEqual(all_sentences, recombined)
        # Budget respected where possible (no single sentence near the cap).
        for chunk in chunks:
            self.assertLessEqual(estimate_tokens(chunk), 50 + max(
                estimate_tokens(s) for s in split_sentences(chunk)
            ))

    def test_oversized_single_sentence_stays_intact(self):
        text = "a" * 300 + "."  # one 100-token sentence, budget 10
        chunks = chunk_transcript(text, max_chunk_tokens=10)
        self.assertEqual(chunks, [text])

    def test_last_sentences_window(self):
        text = make_text(10)
        window = last_sentences(text, 2)
        self.assertEqual(split_sentences(window), split_sentences(text)[-2:])

    def test_last_sentences_zero_or_empty(self):
        self.assertEqual(last_sentences("a. b.", 0), "")
        self.assertEqual(last_sentences("", 3), "")


class TestPromptBuilding(unittest.TestCase):
    def test_no_context_prompt(self):
        system, user = build_chunk_prompts("raw text", "")
        self.assertTrue(user.startswith(NO_CONTEXT_HEADER))
        self.assertIn("raw text", user)

    def test_context_prompt(self):
        system, user = build_chunk_prompts("raw text", "prior context.")
        self.assertIn(CONTEXT_HEADER, user)
        self.assertIn("prior context.", user)
        self.assertIn("raw text", user)


class TestChunkedCleaner(unittest.TestCase):
    """Task 2.2: one LLM call per chunk, bounded context window, concatenation."""

    def test_short_transcript_single_call(self):
        client = FakeClient()
        cleaner = TranscriptCleaner(client, model="m", max_chunk_tokens=100)
        result = cleaner.clean("Hello there. How are you?")
        self.assertEqual(len(client.calls), 1)
        self.assertEqual(result.content, "OUT[1]")
        self.assertEqual(result.metadata["chunks"], 1)
        self.assertTrue(client.calls[0]["user_prompt"].startswith(NO_CONTEXT_HEADER))

    def test_long_transcript_multiple_calls_with_context(self):
        client = FakeClient()
        text = make_text(40)  # ~160 tokens
        cleaner = TranscriptCleaner(
            client, model="m", max_chunk_tokens=50, context_window_sentences=2
        )
        result = cleaner.clean(text)
        self.assertGreater(len(client.calls), 1)
        self.assertEqual(
            result.content,
            " ".join(f"OUT[{i}]" for i in range(1, len(client.calls) + 1)),
        )
        # First call has no context; later calls carry the prior cleaned window.
        self.assertTrue(client.calls[0]["user_prompt"].startswith(NO_CONTEXT_HEADER))
        for call in client.calls[1:]:
            self.assertIn(CONTEXT_HEADER, call["user_prompt"])
            self.assertIn("OUT[", call["user_prompt"])  # prior cleaned text present

    def test_cleaner_failure_annotates_chunk_index(self):
        client = FakeClient(fail_on_call=1)  # second call fails
        cleaner = TranscriptCleaner(client, model="m", max_chunk_tokens=50)
        with self.assertRaises(RuntimeError) as ctx:
            cleaner.clean(make_text(40))
        self.assertEqual(ctx.exception.chunk_index, 1)
        self.assertEqual(ctx.exception.step_name, "cleaner")


class TestChunkedSummarizer(unittest.TestCase):
    """Task 2.3: single-call path and map-reduce path behind one interface."""

    def test_short_text_single_call(self):
        client = FakeClient()
        summarizer = TextSummarizer(client, model="m", max_chunk_tokens=100)
        result = summarizer.summarize("Some cleaned text. More text.")
        self.assertEqual(len(client.calls), 1)
        self.assertEqual(result.content, "OUT[1]")
        self.assertEqual(result.metadata["chunks"], 1)

    def test_long_text_map_reduce(self):
        client = FakeClient()
        text = make_text(40)  # exceeds the 50-token budget
        summarizer = TextSummarizer(client, model="m", max_chunk_tokens=50)
        result = summarizer.summarize(text)
        # map calls + at least one reduce call
        self.assertGreater(len(client.calls), 2)
        self.assertTrue(result.content.startswith("OUT["))
        self.assertGreater(result.metadata["chunks"], 1)

    def test_summarizer_failure_annotates_chunk_index(self):
        client = FakeClient(fail_on_call=0)  # first map call fails
        summarizer = TextSummarizer(client, model="m", max_chunk_tokens=50)
        with self.assertRaises(RuntimeError) as ctx:
            summarizer.summarize(make_text(40))
        self.assertEqual(ctx.exception.chunk_index, 0)
        self.assertEqual(ctx.exception.step_name, "summarizer")


if __name__ == "__main__":
    unittest.main()
