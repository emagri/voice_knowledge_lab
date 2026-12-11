"""Incremental cleaning for the streaming pipeline.

Cleans each raw transcript chunk with the LLM as it is transcribed and
appends results to an append-only cleaned transcript log
(``<run_dir>/cleaned_transcript.jsonl``, JSON Lines of serialized
:class:`~voice_knowledge_lab.models.CleanedSegment` objects).

Context-window behavior and lag contract
----------------------------------------

Each cleaning call sees only a bounded context: the current raw chunk plus
the last ``context_window_sentences`` sentences (default 3, configurable via
``pipeline.cleaner.context_window_sentences``) of previously cleaned text,
included for continuity only — the model is instructed not to repeat or
re-clean it. The prompt is therefore bounded regardless of stream length.

Cleaning is best-effort and may lag the live stream: raw transcription is
never gated on cleaning. Pending chunks queued when the stream ends are
flushed by :meth:`IncrementalCleaner.drain_pending` during finalization, so
the run finishes with a complete cleaned transcript.

Prompt shape (verified by unit tests):

.. code-block:: text

    <system>  CLEANER_SYSTEM_PROMPT + "The previous cleaned text is provided
              ONLY as context ... do not repeat or re-clean it."
    <user>    Previously cleaned transcript (context only — do not repeat it):
              <last N cleaned sentences>

              Clean this new raw transcript chunk:

              <current raw chunk text>

              (with no prior context: "Clean this raw speech transcript:\\n\\n<text>")
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from .cleaner import CLEANER_SYSTEM_PROMPT
from .models import CleanedSegment

CLEANED_LOG_FILENAME = "cleaned_transcript.jsonl"

CLEAN_CHUNK_SYSTEM_PROMPT = (
    CLEANER_SYSTEM_PROMPT
    + "\nThe previous cleaned text is provided ONLY as context for consistency of style "
    + "and terminology. Do not repeat it, summarize it, or re-clean it. "
    + "Clean only the new raw transcript chunk."
)

CONTEXT_HEADER = "Previously cleaned transcript (context only — do not repeat it):"
CHUNK_HEADER = "Clean this new raw transcript chunk:"
NO_CONTEXT_HEADER = "Clean this raw speech transcript:"

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?…])\s+")
MAX_CONTEXT_CHARS = 2000  # hard cap so context stays bounded regardless of punctuation


class CleanedTranscriptLog:
    """Append-only JSONL writer for cleaned transcript segments."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def append(self, segment: CleanedSegment) -> None:
        with self.path.open("a", encoding="utf-8") as f:
            f.write(segment.model_dump_json() + "\n")
            f.flush()

    def read_all(self) -> list[CleanedSegment]:
        if not self.path.exists():
            return []
        segments = []
        with self.path.open("r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    segments.append(CleanedSegment.model_validate_json(line))
        return segments

    def context_text(self, max_sentences: int) -> str:
        """Last ``max_sentences`` sentences of the cleaned transcript so far."""
        segments = self.read_all()
        text = " ".join(s.text.strip() for s in segments if s.text.strip())
        if max_sentences <= 0 or not text:
            return ""
        sentences = [s for s in _SENTENCE_SPLIT.split(text) if s.strip()]
        window = " ".join(sentences[-max_sentences:])
        return window[-MAX_CONTEXT_CHARS:]


def build_cleaning_prompts(
    raw_text: str, context_text: str
) -> tuple[str, str]:
    """Return ``(system_prompt, user_prompt)`` for one cleaning call."""
    if context_text.strip():
        user_prompt = (
            f"{CONTEXT_HEADER}\n{context_text.strip()}\n\n"
            f"{CHUNK_HEADER}\n\n{raw_text.strip()}"
        )
    else:
        user_prompt = f"{NO_CONTEXT_HEADER}\n\n{raw_text.strip()}"
    return CLEAN_CHUNK_SYSTEM_PROMPT, user_prompt


class IncrementalCleaner:
    """Cleans raw chunks with bounded LLM context; appends to the cleaned log."""

    def __init__(
        self,
        client,
        model: str,
        log: CleanedTranscriptLog,
        temperature: float = 0.3,
        context_window_sentences: int = 3,
    ) -> None:
        self.client = client
        self.model = model
        self.log = log
        self.temperature = temperature
        self.context_window_sentences = context_window_sentences

    def clean_chunk(
        self,
        chunk_index: int,
        raw_text: str,
        start_seconds: float = 0.0,
        end_seconds: float = 0.0,
    ) -> str:
        """Clean one raw chunk and append the result; returns the cleaned text."""
        context = self.log.context_text(self.context_window_sentences)
        system_prompt, user_prompt = build_cleaning_prompts(raw_text, context)
        result = self.client.chat(
            step_name="cleaner",
            model=self.model,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            temperature=self.temperature,
        )
        cleaned = result.content.strip()
        self.log.append(
            CleanedSegment(
                chunk_index=chunk_index,
                start_seconds=start_seconds,
                end_seconds=end_seconds,
                text=cleaned,
            )
        )
        return cleaned

    def drain_pending(self, pending: list[dict]) -> None:
        """Clean leftover chunks (e.g. spilled during backpressure) in order."""
        for item in pending:
            self.clean_chunk(
                chunk_index=item["chunk_index"],
                raw_text=item["text"],
                start_seconds=item.get("start_seconds", 0.0),
                end_seconds=item.get("end_seconds", 0.0),
            )


def write_cleaned_transcript(log: CleanedTranscriptLog, out_path: str | Path) -> Path:
    """Write the final human-readable cleaned transcript (plain text)."""
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8") as f:
        for seg in log.read_all():
            f.write(seg.text.strip() + "\n\n")
    return out_path