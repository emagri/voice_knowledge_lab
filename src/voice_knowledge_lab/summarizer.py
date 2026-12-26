"""Batch summarization with a bounded single-call path and a map-reduce fallback.

If the cleaned text fits the single-call budget (``max_chunk_tokens``, same
chars/3 estimate as the LLM client), it is summarized in one call. Otherwise
it is split at sentence boundaries, each chunk is summarized (map), and the
partial summaries are merged (reduce), re-chunking if the merged text still
exceeds the budget. Both paths share the same :meth:`TextSummarizer.summarize`
interface and output format.

On failure inside a chunked pass, the raising exception is annotated with
``chunk_index`` and ``step_name`` so the pipeline can report which chunk
failed.
"""

from __future__ import annotations

import time

from .llm_client import LlamaServerClient
from .schemas import StepResult
from .transcript_chunker import chunk_transcript, estimate_tokens

SUMMARIZER_SYSTEM_PROMPT = """You are a concise summarization assistant.
Summarize the provided cleaned transcript accurately without inventing facts.
Output:
1. A short paragraph overview (2-4 sentences).
2. Key bullet points covering the main ideas and decisions."""

SUMMARIZER_MAP_SYSTEM_PROMPT = (
    SUMMARIZER_SYSTEM_PROMPT
    + "\nThis is one section of a longer transcript: summarize only this section, "
    + "preserving its concrete facts and decisions."
)

SUMMARIZER_REDUCE_SYSTEM_PROMPT = """You are a concise summarization assistant.
You are given partial summaries of sections of a longer cleaned transcript.
Merge them into a single final summary without inventing facts and without
dropping main ideas or decisions.
Output:
1. A short paragraph overview (2-4 sentences).
2. Key bullet points covering the main ideas and decisions."""


class TextSummarizer:
    def __init__(
        self,
        client: LlamaServerClient,
        model: str,
        temperature: float = 0.3,
        max_chunk_tokens: int = 2000,
        target_language: str | None = None,
    ) -> None:
        self.client = client
        self.model = model
        self.temperature = temperature
        self.max_chunk_tokens = max_chunk_tokens
        # Language of the summary (change rationalize-modes-and-target-language).
        # Transcription and cleaning stay in the input's original language;
        # quoted transcript text must remain in its original language too.
        self.target_language = target_language or "en"

    def _language_instruction(self) -> str:
        return (
            f" Write the summary in {self.target_language}."
            " Keep quoted transcript text in the original language."
        )

    def _call(self, system_prompt: str, user_prompt: str, step_name: str = "summarizer") -> str:
        system_prompt = system_prompt + self._language_instruction()
        result = self.client.chat(
            step_name=step_name,
            model=self.model,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            temperature=self.temperature,
        )
        return result.content.strip()

    def summarize(self, cleaned_text: str) -> StepResult:
        start = time.perf_counter()

        if estimate_tokens(cleaned_text) <= self.max_chunk_tokens:
            content = self._call(
                SUMMARIZER_SYSTEM_PROMPT,
                f"Summarize the following cleaned text:\n\n{cleaned_text}",
            )
            chunks_used = 1
        else:
            chunks = chunk_transcript(cleaned_text, self.max_chunk_tokens)
            partials = self._map_chunks(chunks)
            combined = " ".join(p for p in partials if p)
            # Re-chunk and re-summarize while the merged text still exceeds
            # the single-call budget (guards against verbose partials).
            while estimate_tokens(combined) > self.max_chunk_tokens:
                chunks = chunk_transcript(combined, self.max_chunk_tokens)
                if len(chunks) <= 1:
                    break
                partials = self._map_chunks(chunks)
                combined = " ".join(p for p in partials if p)
            content = self._call(
                SUMMARIZER_REDUCE_SYSTEM_PROMPT,
                f"Merge these partial summaries into the final summary:\n\n{combined}",
            )
            chunks_used = len(chunks)

        elapsed = time.perf_counter() - start
        return StepResult(
            step_name="summarizer",
            content=content,
            elapsed_seconds=elapsed,
            metadata={"chunks": chunks_used},
        )

    def _map_chunks(self, chunks: list[str]) -> list[str]:
        partials: list[str] = []
        for index, chunk in enumerate(chunks):
            try:
                partial = self._call(
                    SUMMARIZER_MAP_SYSTEM_PROMPT,
                    f"Summarize the following transcript section:\n\n{chunk}",
                )
            except Exception as exc:  # noqa: BLE001 - annotate for pipeline reporting
                exc.chunk_index = index  # type: ignore[attr-defined]
                exc.step_name = "summarizer"  # type: ignore[attr-defined]
                raise
            partials.append(partial.strip())
        return partials
