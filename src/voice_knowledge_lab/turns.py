"""Turn formation for the batch pipeline.

Groups timed STT segments (:class:`~voice_knowledge_lab.schemas.SttSegment`)
into speaker turns (:class:`~voice_knowledge_lab.schemas.Turn`):

- A segment is never split; turns are unions of whole segments.
- Consecutive segments merge into one turn while their gap stays within
  ``gap_tolerance_seconds`` (silence longer than the tolerance forces a new
  turn) and they carry the same speaker label.
- Speaker labels come from diarizer spans by **majority overlap** when
  detection ran; without spans (detection disabled) every segment gets
  ``constant_label``, and the output structure is identical either way.

Segments with absolute source offsets are expected (see ``stt.py``).
"""

from __future__ import annotations

from .schemas import SpeakerSpan, SttSegment, Turn

# Label used for every turn when speaker detection is disabled or unavailable.
CONSTANT_SPEAKER_LABEL = "SPEAKER_0"
# Default silence gap below which consecutive same-label segments merge.
DEFAULT_GAP_TOLERANCE_SECONDS = 2.0


def _overlap_seconds(a_start: float, a_end: float, b_start: float, b_end: float) -> float:
    """Duration of the intersection of two intervals (0 when disjoint)."""
    return max(0.0, min(a_end, b_end) - max(a_start, b_start))


def assign_label(segment: SttSegment, spans: list[SpeakerSpan]) -> str | None:
    """Label of the diarizer span with the largest overlap with ``segment``.

    A segment straddling two speaker spans gets the majority label; a segment
    with no overlap at all (or an empty span list) yields ``None`` — the
    caller decides the fallback. Half-and-half segments are assigned without
    error (ties go to the first span seen with the maximal overlap).
    """
    best_label: str | None = None
    best_overlap = 0.0
    for span in spans:
        overlap = _overlap_seconds(
            segment.start_seconds,
            segment.end_seconds,
            span.start_seconds,
            span.end_seconds,
        )
        if overlap > best_overlap:
            best_label = span.label
            best_overlap = overlap
    return best_label


def iter_turns(
    segments: list[SttSegment],
    spans: list[SpeakerSpan] | None = None,
    gap_tolerance_seconds: float = DEFAULT_GAP_TOLERANCE_SECONDS,
    constant_label: str = CONSTANT_SPEAKER_LABEL,
):
    """Yield turns as they close, in audio order (lazy, for incremental writes).

    ``spans`` are the diarizer's ``(start, end, label)`` spans; ``None`` means
    detection is disabled and every turn carries ``constant_label``. Turns are
    numbered from 0. A segment is never split across turns.
    """
    ordered = sorted(segments, key=lambda s: s.start_seconds)

    current: list | None = None  # [start, end, label, [texts]]
    index = 0
    for segment in ordered:
        if spans is None:
            label = constant_label
        else:
            label = assign_label(segment, spans) or constant_label
        if current is None:
            current = [segment.start_seconds, segment.end_seconds, label, [segment.text]]
            continue
        gap = segment.start_seconds - current[1]
        if label == current[2] and gap <= gap_tolerance_seconds:
            current[1] = max(current[1], segment.end_seconds)
            current[3].append(segment.text)
        else:
            yield Turn(
                index=index,
                start_seconds=current[0],
                end_seconds=current[1],
                speaker=current[2],
                text=" ".join(current[3]),
            )
            index += 1
            current = [segment.start_seconds, segment.end_seconds, label, [segment.text]]
    if current is not None:
        yield Turn(
            index=index,
            start_seconds=current[0],
            end_seconds=current[1],
            speaker=current[2],
            text=" ".join(current[3]),
        )


def build_turns(
    segments: list[SttSegment],
    spans: list[SpeakerSpan] | None = None,
    gap_tolerance_seconds: float = DEFAULT_GAP_TOLERANCE_SECONDS,
    constant_label: str = CONSTANT_SPEAKER_LABEL,
) -> list[Turn]:
    """Group ``segments`` into an ordered list of turns.

    Thin wrapper over :func:`iter_turns`; see there for the semantics.
    """
    turns: list[Turn] = []
    for turn in iter_turns(segments, spans, gap_tolerance_seconds, constant_label):
        turns.append(turn.model_copy(update={"index": len(turns)}))
    return turns