"""Parse text inputs into speaker turns (change generalized-text-input).

Tiers, cheapest first:

- structured: deterministic ``.srt`` / ``.vtt`` parsers — labels come from
  ``<v Name>`` voice tags or ``voice="Name"`` cue settings, never from a
  model; unlabeled content falls back to the constant speaker label.
- html: readable-text extraction via ``trafilatura`` — navigation, scripts,
  and boilerplate are stripped before the prose tier sees the text.
- prose: LLM monologue/dialogue inference via the shared ``llm_client``,
  chunked like the cleaner so no call sees an unbounded document; best-effort
  — any failure degrades the chunk to one constant-label turn.

Structured turns carry no timings (text-derived turns have no audio clock;
see the speaker-turns delta spec).
"""

from __future__ import annotations

import json
import re

from .schemas import Turn
from .transcript_chunker import chunk_transcript
from .turns import CONSTANT_SPEAKER_LABEL

PROSE_SYSTEM_PROMPT = (
    "You convert text into speaker turns. Decide whether the text is a "
    "monologue (one voice) or a dialogue (several speakers), then split it "
    "into turns. Reply with JSON only, no prose: "
    '{"kind": "monologue" | "dialogue", '
    '"turns": [{"speaker": "NAME", "text": "..."}, ...]}. '
    "For a monologue use one speaker for every turn. Keep the original "
    "wording; never invent content."
)
_JSON_BLOCK_RE = re.compile(r"\{.*\}", re.DOTALL)

_VTT_SKIP_BLOCKS = ("WEBVTT", "NOTE", "STYLE", "REGION")
_VOICE_TAG_OPEN_RE = re.compile(r"<v\s+([^>]+)>")
_VOICE_ATTR_RE = re.compile(r'voice\s*=\s*"([^"]+)"')
_ANY_TAG_RE = re.compile(r"<[^>]+>")


def _split_blocks(text: str) -> list[str]:
    return [b.strip() for b in re.split(r"\n\s*\n", text) if b.strip()]


def _strip_tags(text: str) -> str:
    return _ANY_TAG_RE.sub("", text)


def _label_from_voice_tag(cue: str) -> str | None:
    # The name lives inside the tag: <v Alice>text</v>.
    match = _VOICE_TAG_OPEN_RE.search(cue)
    if match:
        name = match.group(1).strip()
        if name:
            return name
    return None


def _label_from_voice_attr(line: str) -> str | None:
    match = _VOICE_ATTR_RE.search(line)
    return match.group(1).strip() if match else None


def _cues(text: str, skip_header: bool) -> list[tuple[str | None, str]]:
    """Extract (label, content) per cue block; ``skip_header`` drops WEBVTT."""
    cues: list[tuple[str | None, str]] = []
    for block in _split_blocks(text):
        if skip_header and block.startswith(_VTT_SKIP_BLOCKS):
            continue
        lines = block.splitlines()
        # srt blocks may carry a leading numeric index line.
        if lines and lines[0].strip().isdigit():
            lines = lines[1:]
        timing_idx = next((i for i, l in enumerate(lines) if "-->" in l), None)
        if timing_idx is None:
            continue
        timing_line = lines[timing_idx]
        body = "\n".join(lines[:timing_idx] + lines[timing_idx + 1 :])
        label = _label_from_voice_attr(timing_line) or _label_from_voice_tag(body)
        content = _strip_tags(body).strip()
        if content:
            cues.append((label, content))
    return cues


def _assemble(cues: list[tuple[str | None, str]]) -> list[Turn]:
    """Merge consecutive same-speaker cues into turns; unlabeled -> constant."""
    turns: list[Turn] = []
    current_label: str | None = None
    parts: list[str] = []
    for label, content in cues:
        if label != current_label:
            if parts:
                turns.append(
                    Turn(
                        index=len(turns),
                        speaker=current_label or CONSTANT_SPEAKER_LABEL,
                        text=" ".join(parts),
                    )
                )
            current_label, parts = label, [content]
        else:
            parts.append(content)
    if parts:
        turns.append(
            Turn(
                index=len(turns),
                speaker=current_label or CONSTANT_SPEAKER_LABEL,
                text=" ".join(parts),
            )
        )
    if not turns:
        raise ValueError("no cue blocks found: not a valid subtitle document")
    return turns


def extract_html(html: str) -> str:
    """Readable text of an HTML page, without markup or boilerplate noise.

    Raises :class:`ValueError` when nothing readable can be extracted (the
    caller degrades the run rather than ingesting raw markup).
    """
    import trafilatura

    text = trafilatura.extract(
        html, include_comments=False, include_tables=False, no_fallback=False
    )
    if not text or not text.strip():
        raise ValueError("no readable text extracted from HTML")
    return text.strip()


def _parse_prose_chunk(client, model: str, chunk: str, temperature: float) -> list[Turn]:
    """One LLM call turning a prose chunk into turns; raises on bad output."""
    result = client.chat(
        step_name="text_prose",
        model=model,
        system_prompt=PROSE_SYSTEM_PROMPT,
        user_prompt=chunk,
        temperature=temperature,
    )
    content = result.content.strip()
    match = _JSON_BLOCK_RE.search(content)
    if match is None:
        raise ValueError("no JSON object in prose-tier response")
    data = json.loads(match.group(0))
    raw_turns = data.get("turns")
    if not isinstance(raw_turns, list) or not raw_turns:
        raise ValueError("prose-tier response has no turns")
    turns: list[Turn] = []
    for item in raw_turns:
        if not isinstance(item, dict):
            raise ValueError("prose-tier turn is not an object")
        speaker = str(item.get("speaker") or "").strip()
        text = str(item.get("text") or "").strip()
        if not text:
            raise ValueError("prose-tier turn has no text")
        turns.append(Turn(index=len(turns), speaker=speaker or CONSTANT_SPEAKER_LABEL, text=text))
    # A monologue (one distinct speaker) carries the constant label, per the
    # text-ingestion spec.
    if len({t.speaker for t in turns}) == 1:
        turns = [t.model_copy(update={"speaker": CONSTANT_SPEAKER_LABEL}) for t in turns]
    return turns


def parse_prose(client, model: str, text: str, temperature: float = 0.2,
                max_chunk_tokens: int = 2000) -> tuple[list[Turn], dict]:
    """LLM tier: monologue/dialogue inference over chunked prose.

    Best-effort: a chunk whose call fails or whose output cannot be parsed
    degrades to a single constant-label turn, and the degradation is recorded
    in the returned metadata (never aborts the run).
    """
    chunks = chunk_transcript(text, max_chunk_tokens)
    if not chunks:
        raise ValueError("empty text: nothing to parse")
    turns: list[Turn] = []
    degraded_chunks = 0
    for chunk in chunks:
        try:
            chunk_turns = _parse_prose_chunk(client, model, chunk, temperature)
        except Exception:  # noqa: BLE001 - best-effort tier, degrade per chunk
            degraded_chunks += 1
            chunk_turns = [
                Turn(index=0, speaker=CONSTANT_SPEAKER_LABEL, text=chunk.strip())
            ]
        for turn in chunk_turns:
            turns.append(turn.model_copy(update={"index": len(turns)}))
    metadata: dict[str, str | float | int | None] = {
        "chunks": len(chunks),
        "degraded_chunks": degraded_chunks,
    }
    return turns, metadata


def parse_srt(text: str) -> list[Turn]:
    """Deterministic parse of SubRip (``.srt``) content into turns."""
    return _assemble(_cues(text, skip_header=False))


def parse_vtt(text: str) -> list[Turn]:
    """Deterministic parse of WebVTT (``.vtt``) content into turns."""
    return _assemble(_cues(text, skip_header=True))
