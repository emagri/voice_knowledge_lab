"""Unit tests for transcript chunking and chunked cleaning/summarizing
(change harden-batch-pipeline, tasks 2.1-2.3)."""

import unittest

from voice_knowledge_lab.cleaner import (
    CONTEXT_HEADER,
    NO_CONTEXT_HEADER,
    TranscriptCleaner,
    build_chunk_prompts,
)
from voice_knowledge_lab.schemas import PipelineStepError, StepResult
from voice_knowledge_lab.summarizer import TextSummarizer
from voice_knowledge_lab.schemas import Turn
from voice_knowledge_lab.transcript_chunker import (
    chunk_transcript,
    chunk_turns,
    estimate_tokens,
    last_sentences,
    split_sentences,
)


def make_turn(index: int, n_words: int = 30, speaker: str = "SPEAKER_00") -> Turn:
    """A turn whose text is ~n_words short words (estimate: len//3 tokens)."""
    text = " ".join(f"word{i}" for i in range(n_words))
    return Turn(
        index=index,
        start_seconds=float(index) * 100,
        end_seconds=float(index) * 100 + 30,
        speaker=speaker,
        text=text,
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

    def __init__(self, fail_on_call: int | None = None, responses: list[str] | None = None):
        self.calls = []
        self.fail_on_call = fail_on_call
        # Optional fixed response contents (last entry repeats); the language
        # check needs realistic target-language text (design D5).
        self.responses = responses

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
        if self.responses:
            content = self.responses[min(len(self.calls) - 1, len(self.responses) - 1)]
        else:
            content = f"OUT[{len(self.calls)}]"
        return StepResult(
            step_name=step_name,
            content=content,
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
        client = FakeClient(
            responses=["The overview covers the main points and the summary is clear."]
        )
        summarizer = TextSummarizer(client, model="m", max_chunk_tokens=100)
        result = summarizer.summarize("Some cleaned text. More text.")
        self.assertEqual(len(client.calls), 1)
        self.assertEqual(result.content, "The overview covers the main points and the summary is clear.")
        self.assertEqual(result.metadata["chunks"], 1)

    def test_long_text_map_reduce(self):
        client = FakeClient(
            responses=["Partial.", "The final summary is ready and covers the main points."]
        )
        text = make_text(40)  # exceeds the 50-token budget
        summarizer = TextSummarizer(client, model="m", max_chunk_tokens=50)
        result = summarizer.summarize(text)
        # map calls + at least one reduce call
        self.assertGreater(len(client.calls), 2)
        self.assertTrue(result.content.startswith("The final summary"))
        self.assertGreater(result.metadata["chunks"], 1)

    def test_summarizer_failure_annotates_chunk_index(self):
        client = FakeClient(fail_on_call=0)  # first map call fails
        summarizer = TextSummarizer(client, model="m", max_chunk_tokens=50)
        with self.assertRaises(RuntimeError) as ctx:
            summarizer.summarize(make_text(40))
        self.assertEqual(ctx.exception.chunk_index, 0)
        self.assertEqual(ctx.exception.step_name, "summarizer")


class TestTargetLanguage(unittest.TestCase):
    """Change rationalize-modes-and-target-language, task 3.1: the target
    language instruction reaches the summarizer request; it defaults to en."""

    def test_default_target_is_en(self):
        client = FakeClient(
            responses=["The overview covers the main points and the summary is clear."]
        )
        summarizer = TextSummarizer(client, model="m")
        summarizer.summarize("Some cleaned text. More text.")
        self.assertEqual(len(client.calls), 1)
        # Full language name, not only the code (change fix-stt-empty-and-summary-language).
        self.assertIn("Write the summary in English (en).", client.calls[0]["system_prompt"])
        # English target: no prohibition of English.
        self.assertNotIn("Do NOT write the summary in English.", client.calls[0]["system_prompt"])
        self.assertIn(
            "Keep quoted transcript text in the original language.",
            client.calls[0]["system_prompt"],
        )

    def test_explicit_target_language_reaches_request(self):
        client = FakeClient(
            responses=["Il riassunto è pronto e copre i punti principali e le decisioni."]
        )
        summarizer = TextSummarizer(client, model="m", target_language="it")
        summarizer.summarize("Some cleaned text. More text.")
        self.assertIn("Write the summary in Italian (it).", client.calls[0]["system_prompt"])
        # Default language explicitly prohibited when the target is not English.
        self.assertIn("Do NOT write the summary in English.", client.calls[0]["system_prompt"])

    def test_instruction_present_on_map_and_reduce_paths(self):
        client = FakeClient(
            responses=["Il riassunto è pronto e copre i punti principali e le decisioni."]
        )
        summarizer = TextSummarizer(
            client, model="m", target_language="it", max_chunk_tokens=50
        )
        summarizer.summarize(make_text(40))
        self.assertGreater(len(client.calls), 2)  # map calls + a reduce call
        for call in client.calls:
            self.assertIn("Write the summary in Italian (it).", call["system_prompt"])


ENGLISH_RESPONSE = "This is an English summary of the recorded topic."
ITALIAN_RESPONSE = "Il riassunto è pronto e copre i punti principali e le decisioni."


class TestSummarizerLanguageCheck(unittest.TestCase):
    """Change fix-stt-empty-and-summary-language: the target-language check
    with a bounded retry (design D5)."""

    def test_retry_after_wrong_language_succeeds(self):
        client = FakeClient(responses=[ENGLISH_RESPONSE, ITALIAN_RESPONSE])
        summarizer = TextSummarizer(client, model="m", target_language="it")
        result = summarizer.summarize("Some cleaned text. More text.")
        self.assertEqual(len(client.calls), 2)
        self.assertEqual(result.content, ITALIAN_RESPONSE)
        # The retry carries the strengthened directive.
        self.assertIn(
            "MUST be written entirely in Italian", client.calls[1]["system_prompt"]
        )
        self.assertEqual(result.metadata["language_check"], "ok")
        self.assertEqual(result.metadata["language_retries"], 1)

    def test_retry_exhausted_fails_naming_target_language(self):
        client = FakeClient(responses=[ENGLISH_RESPONSE])
        summarizer = TextSummarizer(client, model="m", target_language="it")
        with self.assertRaises(PipelineStepError) as ctx:
            summarizer.summarize("Some cleaned text. More text.")
        err = ctx.exception
        self.assertEqual(err.step_name, "summarizer")
        self.assertEqual(err.details, {"target_language": "it"})
        self.assertIn("Italian", str(err))
        # Bounded: one initial call plus one retry, no more.
        self.assertEqual(len(client.calls), 2)

    def test_unknown_language_skips_check(self):
        client = FakeClient(responses=["OUT[1]"])
        summarizer = TextSummarizer(client, model="m", target_language="xx")
        result = summarizer.summarize("Some cleaned text. More text.")
        self.assertEqual(len(client.calls), 1)
        self.assertEqual(result.content, "OUT[1]")
        self.assertEqual(result.metadata["language_check"], "skipped")
        self.assertEqual(result.metadata["language_retries"], 0)


class TestChunkTurns(unittest.TestCase):
    """Task 7.1: whole turns grouped within the token budget; never split."""

    def test_turns_group_within_budget(self):
        # Each 30-word turn is ~66 estimated tokens; budget 140 -> 2 per chunk.
        turns = [make_turn(i) for i in range(5)]
        budget = 140
        chunks = chunk_turns(turns, max_chunk_tokens=budget)
        self.assertEqual(len(chunks), 3)  # 2 + 2 + 1
        flat = [t for chunk in chunks for t in chunk]
        self.assertEqual(flat, turns)  # nothing added, removed, or reordered
        for chunk in chunks[:-1]:
            self.assertLessEqual(
                sum(estimate_tokens(t.text) for t in chunk), budget
            )

    def test_over_budget_turn_gets_own_group(self):
        small = make_turn(0, n_words=6)
        oversized = make_turn(1, n_words=300)  # ~100 tokens alone
        turns = [small, oversized, make_turn(2, n_words=6)]
        chunks = chunk_turns(turns, max_chunk_tokens=25)
        self.assertEqual(len(chunks), 3)
        self.assertEqual(chunks[1], [oversized])  # never split, own group
        self.assertEqual(chunks[0], [small])
        self.assertEqual(chunks[2], [make_turn(2, n_words=6)])

    def test_single_sentence_turn(self):
        turn = Turn(
            index=0,
            start_seconds=0.0,
            end_seconds=2.0,
            speaker="SPEAKER_00",
            text="Ciao.",
        )
        chunks = chunk_turns([turn], max_chunk_tokens=25)
        self.assertEqual(chunks, [[turn]])

    def test_empty_input(self):
        self.assertEqual(chunk_turns([], max_chunk_tokens=25), [])

    def test_chunk_never_splits_a_turn(self):
        turns = [make_turn(i, n_words=8) for i in range(20)]
        chunks = chunk_turns(turns, max_chunk_tokens=10)
        for chunk in chunks:
            for turn in chunk:
                self.assertIn(turn, turns)
        self.assertEqual([t.index for c in chunks for t in c], list(range(20)))


if __name__ == "__main__":
    unittest.main()
