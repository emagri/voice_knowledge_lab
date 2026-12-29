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

import re
import time

from .llm_client import LlamaServerClient
from .schemas import PipelineStepError, StepResult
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


# Code -> full language name for the target-language directive (design D5);
# unknown codes fall back to the raw code. Kept small on purpose.
_LANGUAGE_NAMES = {
    "en": "English",
    "it": "Italian",
    "fr": "French",
    "es": "Spanish",
    "de": "German",
    "pt": "Portuguese",
    "nl": "Dutch",
    "ru": "Russian",
    "pl": "Polish",
    "tr": "Turkish",
    "ar": "Arabic",
    "zh": "Chinese",
    "ja": "Japanese",
    "ko": "Korean",
}

# Common function words per language for the stopword-based language check
# (design D5): a response counts as being in the target language when it
# contains at least two distinct target-language stopwords. Unknown target
# codes skip the check entirely. Heuristic on purpose - no new dependency.
_LANGUAGE_STOPWORDS: dict[str, frozenset[str]] = {
    "en": frozenset(
        "the and is are was were of to in that it for with as on not this be "
        "have from or an by at which has had".split()
    ),
    "it": frozenset(
        "il lo la i gli le un uno una di a da in con su per tra fra che non "
        "è sono del della dei delle al alla si come più anche questo questa "
        "ma o se nel nella".split()
    ),
    "fr": frozenset(
        "le la les un une des de du aux avec pour dans sur que qui est sont "
        "ne pas ce il elle je tu nous vous ils elles mon ma mes son sa ses "
        "au à et en plus tout".split()
    ),
    "es": frozenset(
        "el la los las un una unos unas de del al en con por para que es son "
        "no se su sus mi tu le les yo él ella nosotros".split()
    ),
    "de": frozenset(
        "der die das den dem des ein eine und ist sind nicht mit für auf von "
        "zu im am um es sie er wir ihr ich du auch als wie".split()
    ),
    "pt": frozenset(
        "o a os as um uma de do da dos das em com para por que é são não se "
        "na no nas nos ao aos eu tu ele ela nós eles elas meu sua".split()
    ),
}

# Minimum distinct stopwords for a response to count as target-language.
_LANGUAGE_CHECK_MIN_STOPWORDS = 2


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

    def _language_instruction(self, strengthened: bool = False) -> str:
        """Explicit target-language directive (change fix-stt-empty-and-summary-language).

        Names the full language (not only the code), prohibits the default
        language (English) when the target is not English, and - on the retry
        after a failed language check - states the requirement as mandatory.
        """
        code = self.target_language
        name = _LANGUAGE_NAMES.get(code, code)
        parts = [f" Write the summary in {name} ({code})."]
        if code != "en":
            parts.append(" Do NOT write the summary in English.")
        if strengthened:
            parts.append(
                f" The summary MUST be written entirely in {name}; a response "
                "that is not in that language will be rejected."
            )
        parts.append(" Keep quoted transcript text in the original language.")
        return "".join(parts)

    def _call(
        self,
        system_prompt: str,
        user_prompt: str,
        step_name: str = "summarizer",
        strengthened: bool = False,
    ) -> str:
        system_prompt = system_prompt + self._language_instruction(strengthened)
        result = self.client.chat(
            step_name=step_name,
            model=self.model,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            temperature=self.temperature,
        )
        return result.content.strip()

    def _language_ok(self, content: str) -> bool | None:
        """Stopword heuristic; ``None`` means the check does not apply."""
        stops = _LANGUAGE_STOPWORDS.get(self.target_language)
        if stops is None:
            return None
        tokens = set(re.findall(r"[\w']+", content.lower()))
        return len(tokens & stops) >= _LANGUAGE_CHECK_MIN_STOPWORDS

    def _final_summary_call(self, system_prompt: str, user_prompt: str) -> tuple[str, dict]:
        """Final summary call with a bounded language check (design D5).

        Checks the response against the target language; on failure retries
        once with a strengthened directive, then fails naming the step and
        the target language. Unknown target codes skip the check.
        """
        content = self._call(system_prompt, user_prompt)
        ok = self._language_ok(content)
        if ok is None:
            return content, {"language_check": "skipped", "language_retries": 0}
        if ok:
            return content, {"language_check": "ok", "language_retries": 0}
        retries = 1
        content = self._call(system_prompt, user_prompt, strengthened=True)
        if self._language_ok(content):
            return content, {"language_check": "ok", "language_retries": retries}
        name = _LANGUAGE_NAMES.get(self.target_language, self.target_language)
        raise PipelineStepError(
            "summarizer",
            details={"target_language": self.target_language},
            cause=RuntimeError(
                f"summarization responses are not in the target language "
                f"({name}) after {retries} retry"
            ),
        )

    def summarize(self, cleaned_text: str) -> StepResult:
        start = time.perf_counter()

        lang_meta: dict[str, str | int] = {}
        if estimate_tokens(cleaned_text) <= self.max_chunk_tokens:
            content, lang_meta = self._final_summary_call(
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
            content, lang_meta = self._final_summary_call(
                SUMMARIZER_REDUCE_SYSTEM_PROMPT,
                f"Merge these partial summaries into the final summary:\n\n{combined}",
            )
            chunks_used = len(chunks)

        elapsed = time.perf_counter() - start
        return StepResult(
            step_name="summarizer",
            content=content,
            elapsed_seconds=elapsed,
            metadata={"chunks": chunks_used, **lang_meta},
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
