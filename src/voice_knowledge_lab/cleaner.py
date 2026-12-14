"""Batch transcript cleaning with bounded, chunked LLM calls.

Long transcripts are split at sentence boundaries (see
:mod:`~voice_knowledge_lab.transcript_chunker`); each chunk is cleaned with
its own LLM call. Every call after the first carries a bounded window of the
last ``context_window_sentences`` cleaned sentences as context only — the
model is instructed not to repeat or re-clean it (same prompt shape as the
streaming pipeline's incremental cleaning). The cleaned output is the
concatenation of the per-chunk results.

On failure, the raising exception is annotated with ``chunk_index`` and
``step_name`` so the pipeline can report which chunk failed.
"""

from __future__ import annotations

import time

from .llm_client import LlamaServerClient
from .schemas import StepResult
from .transcript_chunker import chunk_transcript, last_sentences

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
