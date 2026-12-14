"""Batch transcript cleaning with bounded, chunked LLM calls.

The batch cleaner operates on whole turns (change
add-speaker-turns-to-batch-pipeline): turns are grouped within the token
budget (see :func:`~voice_knowledge_lab.transcript_chunker.chunk_turns`),
each group is sent as a numbered list, and the JSON array that comes back is
repaired against the input by index — turn count, speaker labels and start
times survive the call. Every call after the first carries a bounded window
of the last ``context_window_sentences`` cleaned sentences as context only;
the model is instructed not to repeat or re-clean it.

The legacy :meth:`TranscriptCleaner.clean` (sentence-chunked text in, text
out) is kept for the summarizer-style text path; the batch pipeline uses
:meth:`TranscriptCleaner.clean_turns`.

On failure, the raising exception is annotated with ``chunk_index`` and
``step_name`` so the pipeline can report which chunk failed.
"""

from __future__ import annotations

import json
import re
import time
from typing import Callable

from .llm_client import LlamaServerClient
from .schemas import BatchCleanResult, StepResult, Turn
from .transcript_chunker import chunk_transcript, chunk_turns, last_sentences

CLEANER_SYSTEM_PROMPT = """You are a transcript cleaning assistant.
Fix punctuation, capitalization, sentence boundaries, filler words (like "um", "uh"), and obvious speech-to-text typos.
Do NOT add new facts, opinions, or assumptions. Preserve the speaker's original meaning and tone.
Return only the cleaned transcript text."""

CLEAN_CHUNK_SYSTEM_PROMPT = (
    CLEANER_SYSTEM_PROMPT
    + "\nThe previous cleaned text is provided ONLY as context for consistency of style "
    + "and terminology. Do not repeat it, summarize it, or re-clean it. "
    + "Clean only the new raw transcript chunk."
)

CONTEXT_HEADER = "Previously cleaned transcript (context only — do not repeat it):"
CHUNK_HEADER = "Clean this new raw transcript chunk:"
NO_CONTEXT_HEADER = "Clean this raw speech transcript:"

CLEAN_TURNS_SYSTEM_PROMPT = """You are a transcript cleaning assistant.
Fix punctuation, capitalization, sentence boundaries, filler words (like "um", "uh"), and obvious speech-to-text typos.
Do NOT add new facts, opinions, or assumptions. Preserve the speaker's original meaning and tone.
You are given numbered turns. Reply with ONLY a JSON array of strings: one cleaned string per numbered turn, in the same order, without the numbers. No other text."""

CLEAN_TURNS_CHUNK_SYSTEM_PROMPT = (
    CLEAN_TURNS_SYSTEM_PROMPT
    + "\nThe previously cleaned turns are provided ONLY as context for consistency of style "
    + "and terminology. Do not repeat them or re-clean them. "
    + "Clean only the new numbered turns."
)

_JSON_ARRAY = re.compile(r"\[.*\]", re.DOTALL)


def parse_json_array(response: str) -> list[str] | None:
    """Extract a JSON array of strings from an LLM response, or ``None``.

    Tolerates code fences and surrounding prose by extracting the first
    bracketed block; returns ``None`` when no valid array can be recovered.
    """
    text = response.strip()
    candidates = [text]
    fenced = re.search(r"```(?:json)?\s*(.*?)\s*```", text, re.DOTALL)
    if fenced:
        candidates.insert(0, fenced.group(1))
    bracketed = _JSON_ARRAY.search(text)
    if bracketed:
        candidates.append(bracketed.group(0))
    for candidate in candidates:
        try:
            parsed = json.loads(candidate)
        except (json.JSONDecodeError, ValueError):
            continue
        if isinstance(parsed, list):
            return [str(item) for item in parsed]
    return None


def repair_against_input(chunk: list[Turn], cleaned: list[str] | None) -> list[str]:
    """Align a parsed array to the input turns by index.

    A short array leaves trailing turns with their raw text; extra entries are
    ignored; ``None`` (unparseable response) keeps every raw text. The model
    is never trusted to have preserved the turn list itself.
    """
    if cleaned is None:
        return [turn.text for turn in chunk]
    texts: list[str] = []
    for position, turn in enumerate(chunk):
        if position < len(cleaned) and cleaned[position].strip():
            texts.append(cleaned[position].strip())
        else:
            texts.append(turn.text)
    return texts


def build_turn_prompts(group: list[Turn], context_text: str) -> tuple[str, str]:
    """Return ``(system_prompt, user_prompt)`` for one numbered turn group."""
    numbered = "\n".join(f"[{i}] {turn.text}" for i, turn in enumerate(group))
    if context_text.strip():
        user_prompt = (
            f"{CONTEXT_HEADER}\n{context_text.strip()}\n\n"
            f"Clean these numbered turns:\n\n{numbered}"
        )
        return CLEAN_TURNS_CHUNK_SYSTEM_PROMPT, user_prompt
    return CLEAN_TURNS_SYSTEM_PROMPT, f"Clean these numbered turns:\n\n{numbered}"


def build_chunk_prompts(chunk_text: str, context_text: str) -> tuple[str, str]:
    """Return ``(system_prompt, user_prompt)`` for one cleaning call."""
    if context_text.strip():
        user_prompt = (
            f"{CONTEXT_HEADER}\n{context_text.strip()}\n\n"
            f"{CHUNK_HEADER}\n\n{chunk_text.strip()}"
        )
    else:
        user_prompt = f"{NO_CONTEXT_HEADER}\n\n{chunk_text.strip()}"
    return CLEAN_CHUNK_SYSTEM_PROMPT, user_prompt


class TranscriptCleaner:
    def __init__(
        self,
        client: LlamaServerClient,
        model: str,
        temperature: float = 0.3,
        max_chunk_tokens: int = 2000,
        context_window_sentences: int = 3,
    ) -> None:
        self.client = client
        self.model = model
        self.temperature = temperature
        self.max_chunk_tokens = max_chunk_tokens
        self.context_window_sentences = context_window_sentences

    def clean(self, raw_transcript: str) -> StepResult:
        start = time.perf_counter()
        chunks = chunk_transcript(raw_transcript, self.max_chunk_tokens)
        cleaned_parts: list[str] = []

        for index, chunk in enumerate(chunks):
            context = last_sentences(" ".join(cleaned_parts), self.context_window_sentences)
            system_prompt, user_prompt = build_chunk_prompts(chunk, context)
            try:
                result = self.client.chat(
                    step_name="cleaner",
                    model=self.model,
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                    temperature=self.temperature,
                )
            except Exception as exc:  # noqa: BLE001 - annotate for pipeline reporting
                exc.chunk_index = index  # type: ignore[attr-defined]
                exc.step_name = "cleaner"  # type: ignore[attr-defined]
                raise
            cleaned_parts.append(result.content.strip())

        content = " ".join(part for part in cleaned_parts if part)
        elapsed = time.perf_counter() - start
        return StepResult(
            step_name="cleaner",
            content=content,
            elapsed_seconds=elapsed,
            metadata={"chunks": len(chunks)},
        )

    def clean_turns(
        self,
        turns: list[Turn],
        on_chunk: Callable[[list[Turn]], None] | None = None,
    ) -> BatchCleanResult:
        """Clean a turn list: numbered groups in, JSON array out, index-repaired.

        Whole turns are sent per call (see :func:`~voice_knowledge_lab.
        transcript_chunker.chunk_turns`); the response is parsed back to a
        JSON array and repaired against the input by index, so a short or
        mis-ordered response cannot add, remove, merge, or reorder turns.
        Speaker label and start time are carried by the pipeline, not asked
        of the model: every cleaned turn keeps the raw turn's ``speaker``,
        ``start_seconds`` and ``end_seconds``.

        ``on_chunk`` is invoked after each cleaned chunk with the turns
        cleaned so far (a fresh list), so the caller can persist incremental
        progress before a later chunk fails.
        """
        start = time.perf_counter()
        groups = chunk_turns(turns, self.max_chunk_tokens)
        cleaned: list[Turn] = []
        cleaned_text_parts: list[str] = []
        unparseable_chunks = 0

        for index, group in enumerate(groups):
            context = last_sentences(" ".join(cleaned_text_parts), self.context_window_sentences)
            system_prompt, user_prompt = build_turn_prompts(group, context)
            try:
                result = self.client.chat(
                    step_name="cleaner",
                    model=self.model,
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                    temperature=self.temperature,
                )
            except Exception as exc:  # noqa: BLE001 - annotate for pipeline reporting
                exc.chunk_index = index  # type: ignore[attr-defined]
                exc.step_name = "cleaner"  # type: ignore[attr-defined]
                raise
            parsed = parse_json_array(result.content)
            if parsed is None:
                unparseable_chunks += 1
            texts = repair_against_input(group, parsed)
            for position, turn in enumerate(group):
                cleaned.append(
                    turn.model_copy(update={"index": len(cleaned), "text": texts[position]})
                )
                cleaned_text_parts.append(texts[position])
            if on_chunk is not None:
                on_chunk(list(cleaned))

        return BatchCleanResult(
            turns=cleaned,
            elapsed_seconds=time.perf_counter() - start,
            metadata={
                "chunks": len(groups),
                "unparseable_chunks": unparseable_chunks,
            },
        )
