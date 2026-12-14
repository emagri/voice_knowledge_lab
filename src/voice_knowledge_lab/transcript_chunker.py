"""Sentence-boundary chunking for batch transcripts.

Splits a transcript into chunks of at most ``max_chunk_tokens`` (estimated as
``len(text) // 3``, consistent with the LLM client's token estimate) at
sentence boundaries, so no LLM call ever receives an unbounded transcript.
A single sentence longer than the budget becomes its own chunk (never cut
mid-sentence).

Also provides :func:`last_sentences` for the bounded context window carried
between consecutive chunks (same approach as the streaming pipeline's
``context_window_sentences``).
"""

from __future__ import annotations

import re

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?…])\s+")

# Hard cap so the carried context stays bounded regardless of punctuation.
MAX_CONTEXT_CHARS = 2000


def estimate_tokens(text: str) -> int:
    """Rough token estimate (chars / 3), same heuristic as the LLM client."""
    return len(text) // 3


def split_sentences(text: str) -> list[str]:
    """Split text into sentences on terminal punctuation followed by whitespace."""
    return [s for s in _SENTENCE_SPLIT.split(text.strip()) if s.strip()]


def chunk_transcript(text: str, max_chunk_tokens: int = 2000) -> list[str]:
    """Split ``text`` into chunks of at most ``max_chunk_tokens`` estimated tokens.

    Chunks break at sentence boundaries. Returns an empty list for empty
    input; a single sentence exceeding the budget is emitted as its own chunk.
    """
    sentences = split_sentences(text)
    if not sentences:
        return []

    chunks: list[str] = []
    current: list[str] = []
    current_tokens = 0
    for sentence in sentences:
        sentence_tokens = estimate_tokens(sentence)
        if current and current_tokens + sentence_tokens > max_chunk_tokens:
            chunks.append(" ".join(current))
            current = []
            current_tokens = 0
        current.append(sentence)
        current_tokens += sentence_tokens
    if current:
        chunks.append(" ".join(current))
    return chunks


def last_sentences(text: str, n: int, max_chars: int = MAX_CONTEXT_CHARS) -> str:
    """Last ``n`` sentences of ``text`` (bounded by ``max_chars``), or ``""``."""
    if n <= 0 or not text.strip():
        return ""
    sentences = split_sentences(text)
    window = " ".join(sentences[-n:])
    return window[-max_chars:]
