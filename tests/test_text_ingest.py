"""Unit tests for the deterministic subtitle parsers (text_ingest.py).

Change generalized-text-input, task 2.1: .srt and .vtt content becomes
speaker turns with no model involvement; unlabeled content falls back to
the constant speaker label; consecutive same-speaker cues merge.
"""

import json
import unittest
from pathlib import Path
from types import SimpleNamespace

from voice_knowledge_lab.schemas import StepResult
from voice_knowledge_lab.text_ingest import (
    extract_html,
    parse_prose,
    parse_srt,
    parse_vtt,
)
from voice_knowledge_lab.turns import CONSTANT_SPEAKER_LABEL

FIXTURE = Path(__file__).parent / "fixtures" / "sample_article.html"

SRT_TWO_SPEAKERS = """\
1
00:00:01,000 --> 00:00:03,000
<v Alice>Hello there</v>

2
00:00:03,500 --> 00:00:05,000
<v Bob>Hi Alice</v>

3
00:00:05,200 --> 00:00:07,000
<v Alice>Nice to meet you</v>
"""

SRT_UNLABELED = """\
1
00:00:01,000 --> 00:00:03,000
Just words, no voice tags.

2
00:00:03,500 --> 00:00:05,000
More words.
"""

VTT_DOC = """\
WEBVTT

00:00:01.000 --> 00:00:03.000 voice="Alice"
<v Alice>Hello there</v>

00:00:03.500 --> 00:00:05.000
<v Bob>Hi Alice</v>
"""


class TestSrtParsing(unittest.TestCase):
    def test_voice_tags_produce_speaker_turns(self):
        turns = parse_srt(SRT_TWO_SPEAKERS)
        self.assertEqual([t.speaker for t in turns], ["Alice", "Bob", "Alice"])
        self.assertEqual([t.text for t in turns], ["Hello there", "Hi Alice", "Nice to meet you"])
        self.assertEqual([t.index for t in turns], [0, 1, 2])
        for turn in turns:
            self.assertIsNone(turn.start_seconds)
            self.assertIsNone(turn.end_seconds)

    def test_consecutive_same_speaker_cues_merge(self):
        srt = """\
1
00:00:01,000 --> 00:00:02,000
<v Alice>First</v>

2
00:00:02,100 --> 00:00:03,000
<v Alice>Second</v>

3
00:00:03,100 --> 00:00:04,000
<v Bob>Other</v>
"""
        turns = parse_srt(srt)
        self.assertEqual(len(turns), 2)
        self.assertEqual(turns[0].text, "First Second")
        self.assertEqual(turns[1].speaker, "Bob")

    def test_unlabeled_content_uses_constant_label(self):
        turns = parse_srt(SRT_UNLABELED)
        self.assertTrue(all(t.speaker == CONSTANT_SPEAKER_LABEL for t in turns))
        self.assertEqual(len(turns), 1)  # same (constant) speaker merges

    def test_garbage_input_raises(self):
        with self.assertRaises(ValueError):
            parse_srt("this is not a subtitle file")


class TestVttParsing(unittest.TestCase):
    def test_header_skipped_and_labels_extracted(self):
        turns = parse_vtt(VTT_DOC)
        self.assertEqual([t.speaker for t in turns], ["Alice", "Bob"])
        self.assertEqual(turns[0].text, "Hello there")

    def test_garbage_input_raises(self):
        with self.assertRaises(ValueError):
            parse_vtt("WEBVTT\n\nnot a cue block")


def fake_llm(payload: str | None, error: Exception | None = None):
    """Stub LLM client: returns ``payload`` as content, or raises ``error``."""
    def chat(step_name, model, system_prompt, user_prompt, temperature=0.2):
        if error is not None:
            raise error
        return StepResult(step_name=step_name, content=payload, elapsed_seconds=0.01)

    return SimpleNamespace(chat=chat)


class TestProseTier(unittest.TestCase):
    def test_dialogue_yields_multiple_speakers(self):
        payload = json.dumps(
            {
                "kind": "dialogue",
                "turns": [
                    {"speaker": "Alice", "text": "Hello?"},
                    {"speaker": "Bob", "text": "Yes?"},
                ],
            }
        )
        turns, metadata = parse_prose(fake_llm(payload), "m", "Hello? Yes?")
        self.assertEqual([t.speaker for t in turns], ["Alice", "Bob"])
        self.assertEqual(metadata["degraded_chunks"], 0)

    def test_monologue_uses_constant_label(self):
        payload = json.dumps(
            {"kind": "monologue", "turns": [{"speaker": "Author", "text": "Once upon a time."}]}
        )
        turns, _ = parse_prose(fake_llm(payload), "m", "Once upon a time.")
        self.assertEqual([t.speaker for t in turns], [CONSTANT_SPEAKER_LABEL])

    def test_client_failure_degrades_to_constant_label(self):
        turns, metadata = parse_prose(
            fake_llm(None, error=RuntimeError("server down")), "m", "Some prose here."
        )
        self.assertEqual([t.speaker for t in turns], [CONSTANT_SPEAKER_LABEL])
        self.assertIn("Some prose here.", turns[0].text)
        self.assertEqual(metadata["degraded_chunks"], 1)

    def test_unparseable_output_degrades(self):
        turns, metadata = parse_prose(fake_llm("I cannot help with that."), "m", "Prose.")
        self.assertEqual([t.speaker for t in turns], [CONSTANT_SPEAKER_LABEL])
        self.assertEqual(metadata["degraded_chunks"], 1)

    def test_long_text_is_chunked(self):
        payload = json.dumps({"kind": "monologue", "turns": [{"speaker": "X", "text": "ok"}]})
        long_text = "Sentence number " + " filler. " * 500
        turns, metadata = parse_prose(
            fake_llm(payload), "m", long_text, max_chunk_tokens=100
        )
        self.assertGreater(metadata["chunks"], 1)
        self.assertEqual([t.index for t in turns], list(range(len(turns))))


class TestHtmlExtraction(unittest.TestCase):
    def test_boilerplate_is_stripped_and_body_kept(self):
        text = extract_html(FIXTURE.read_text(encoding="utf-8"))
        # Article body survives...
        self.assertIn("quick brown fox", text)
        self.assertIn("second paragraph", text)
        # ...navigation, scripts, and footer boilerplate do not.
        self.assertNotIn("Privacy policy", text)
        self.assertNotIn("console.log", text)
        self.assertNotIn("<", text)

    def test_empty_page_raises(self):
        with self.assertRaises(ValueError):
            extract_html("<html><body></body></html>")


if __name__ == "__main__":
    unittest.main()
