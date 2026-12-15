"""Turn formation for the batch pipeline.

Groups timed STT segments (:class:`~voice_knowledge_lab.schemas.SttSegment`)
into speaker turns (:class:`~voice_knowledge_lab.schemas.Turn`):

- A segment is never split; turns are unions of whole segments.
- Consecutive segments merge into one turn while their gap stays within
  ``gap_tolerance_seconds`` (silence longer than the tolerance forces a new
  turn), they carry the same speaker label, and adding the next segment
  would not push the turn past ``max_turn_duration_seconds`` (the bound
  keeps continuous audio — no silence gaps to split on — from collapsing
  into one oversized turn; change fix-cleaned-turn-parsing-and-diarization-env).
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
# Label groups shorter than this are treated as diarizer flicker and merged
# into their larger neighbour instead of splitting a segment (design decision 9).
DEFAULT_MIN_SPLIT_SPAN_SECONDS = 0.75
# A turn never spans longer than this: when the next segment would push past
# the cap, the turn ends at the last segment boundary within the cap. A single
# segment longer than the cap still stays whole (segments are never split).
DEFAULT_MAX_TURN_DURATION_SECONDS = 120.0


def _overlap_seconds(a_start: float, a_end: float, b_start: float, b_end: float) -> float:
    """Duration of the intersection of two intervals (0 when disjoint)."""
    return max(0.0, min(a_end, b_end) - max(a_start, b_start))


def _best_span_label(start: float, end: float, spans: list[SpeakerSpan]) -> str | None:
    """Label of the best-matching span over ``[start, end]``, or ``None``.

    Majority overlap wins; on equal overlap the **shorter (more specific)**
    span wins, because pyannote emits nested refinement hypotheses — a large
    span containing a small one of another label must not swallow the small
    one on a tie. No overlap yields ``None``.
    """
    best_key: tuple[float, float] | None = None
    best_label: str | None = None
    for span in spans:
        overlap = _overlap_seconds(start, end, span.start_seconds, span.end_seconds)
        if overlap <= 0:
            continue
        duration = span.end_seconds - span.start_seconds
        key = (overlap, -duration)
        if best_key is None or key > best_key:
            best_key = key
            best_label = span.label
    return best_label


def assign_label(segment: SttSegment, spans: list[SpeakerSpan]) -> str | None:
    """Label of the diarizer span with the largest overlap with ``segment``.

    A segment straddling two speaker spans gets the majority label; a segment
    with no overlap at all (or an empty span list) yields ``None`` — the
    caller decides the fallback. Ties go to the more specific (shorter) span
    (see :func:`_best_span_label`).
    """
    return _best_span_label(segment.start_seconds, segment.end_seconds, spans)


def iter_turns(
    segments: list[SttSegment],
    spans: list[SpeakerSpan] | None = None,
    gap_tolerance_seconds: float = DEFAULT_GAP_TOLERANCE_SECONDS,
    constant_label: str = CONSTANT_SPEAKER_LABEL,
    max_turn_duration_seconds: float | None = DEFAULT_MAX_TURN_DURATION_SECONDS,
):
    """Yield turns as they close, in audio order (lazy, for incremental writes).

    ``spans`` are the diarizer's ``(start, end, label)`` spans; ``None`` means
    detection is disabled and every turn carries ``constant_label``. Turns are
    numbered from 0. A segment is never split across turns. ``max_turn_duration_seconds``
    bounds turn length (``None`` disables the bound): a segment that would push
    the current turn past the cap starts a new turn instead.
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
        prospective_end = max(current[1], segment.end_seconds)
        exceeds_cap = (
            max_turn_duration_seconds is not None
            and (prospective_end - current[0]) > max_turn_duration_seconds
        )
        if (
            label == current[2]
            and gap <= gap_tolerance_seconds
            and not exceeds_cap
        ):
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


def _word_label(word, spans: list[SpeakerSpan]) -> str | None:
    """Label of the best-matching span for one word (None if none).

    Same majority-overlap rule as :func:`assign_label`, including the
    more-specific-span tie-break for nested diarizer hypotheses.
    """
    return _best_span_label(word.start_seconds, word.end_seconds, spans)


def split_segment_at_speaker_changes(
    segment: SttSegment,
    spans: list[SpeakerSpan],
    min_span_seconds: float = DEFAULT_MIN_SPLIT_SPAN_SECONDS,
) -> list[SttSegment]:
    """Split one word-timed segment at detected speaker changes.

    Words are labelled by majority span overlap, consecutive same-label words
    group together, and label groups shorter than ``min_span_seconds`` are
    merged into their larger neighbour (diarizer flicker does not split).
    Splits land on word boundaries only; the original text is partitioned at
    whitespace so no word is cut. Segments without word timings pass through
    unchanged (returned as a single-element list).
    """
    if not segment.words or not spans:
        return [segment]

    # Label each word; unlabelled words (no span overlap) inherit the previous.
    labels: list[str | None] = []
    previous: str | None = None
    for word in segment.words:
        label = _word_label(word, spans)
        if label is None:
            label = previous
        labels.append(label)
        if label is not None:
            previous = label

    # Group consecutive same-label words.
    groups: list[dict] = []  # {label, first, last, word_count}
    for word, label in zip(segment.words, labels):
        if label is None:
            # No label anywhere yet (no span overlap at all): one trailing group.
            if groups:
                groups[-1]["last"] = word
                groups[-1]["word_count"] += 1
            else:
                groups.append(
                    {"label": None, "first": word, "last": word, "word_count": 1}
                )
            continue
        if groups and groups[-1]["label"] == label:
            groups[-1]["last"] = word
            groups[-1]["word_count"] += 1
        else:
            groups.append(
                {"label": label, "first": word, "last": word, "word_count": 1}
            )

    # Flicker guard: merge groups shorter than the threshold into the larger
    # labelled neighbour on either side.
    changed = True
    while changed and len(groups) > 1:
        changed = False
        for position, group in enumerate(groups):
            if group["label"] is None:
                continue
            duration = group["last"].end_seconds - group["first"].start_seconds
            if duration >= min_span_seconds:
                continue
            neighbours = []
            if position > 0:
                left = groups[position - 1]
                neighbours.append(
                    ("left", left["last"].end_seconds - left["first"].start_seconds)
                )
            if position < len(groups) - 1:
                right = groups[position + 1]
                neighbours.append(
                    ("right", right["last"].end_seconds - right["first"].start_seconds)
                )
            if not neighbours:
                continue
            side, _ = max(neighbours, key=lambda item: item[1])
            if side == "left":
                neighbour = groups[position - 1]
                group["first"] = neighbour["first"]
                neighbour["last"] = group["last"]
                neighbour["word_count"] += group["word_count"]
                if neighbour["label"] is None:
                    neighbour["label"] = group["label"]
                del groups[position]
            else:
                neighbour = groups[position + 1]
                group["last"] = neighbour["last"]
                neighbour["first"] = group["first"]
                neighbour["word_count"] += group["word_count"]
                if neighbour["label"] is None:
                    neighbour["label"] = group["label"]
                del groups[position]
            changed = True
            break

    # Re-merge adjacent groups that ended up with the same label.
    consolidated: list[dict] = []
    for group in groups:
        if (
            consolidated
            and group["label"] is not None
            and consolidated[-1]["label"] == group["label"]
        ):
            consolidated[-1]["last"] = group["last"]
            consolidated[-1]["word_count"] += group["word_count"]
        else:
            consolidated.append(group)
    groups = consolidated

    # Partition the original text at whitespace across the surviving groups.
    tokens = segment.text.split()
    total_words = sum(group["word_count"] for group in groups)
    use_tokens = len(tokens) == total_words and total_words > 0

    pieces: list[SttSegment] = []
    token_cursor = 0
    for group in groups:
        words = [
            word
            for word in segment.words
            if group["first"].start_seconds <= word.start_seconds
            and word.end_seconds <= group["last"].end_seconds + 1e-9
        ]
        if use_tokens:
            text = " ".join(tokens[token_cursor : token_cursor + group["word_count"]])
            token_cursor += group["word_count"]
        else:
            # faster-whisper word tokens carry their leading space.
            text = "".join(word.word for word in words).strip()
        if not text:
            continue
        pieces.append(
            SttSegment(
                start_seconds=words[0].start_seconds if words else group["first"].start_seconds,
                end_seconds=words[-1].end_seconds if words else group["last"].end_seconds,
                text=text,
                words=words,
            )
        )
    return pieces or [segment]


def split_segments(
    segments: list[SttSegment],
    spans: list[SpeakerSpan],
    min_span_seconds: float = DEFAULT_MIN_SPLIT_SPAN_SECONDS,
) -> list[SttSegment]:
    """Split every segment at detected speaker changes (see single-segment fn)."""
    result: list[SttSegment] = []
    for segment in segments:
        result.extend(
            split_segment_at_speaker_changes(segment, spans, min_span_seconds)
        )
    return result


def build_turns(
    segments: list[SttSegment],
    spans: list[SpeakerSpan] | None = None,
    gap_tolerance_seconds: float = DEFAULT_GAP_TOLERANCE_SECONDS,
    constant_label: str = CONSTANT_SPEAKER_LABEL,
    max_turn_duration_seconds: float | None = DEFAULT_MAX_TURN_DURATION_SECONDS,
) -> list[Turn]:
    """Group ``segments`` into an ordered list of turns.

    Thin wrapper over :func:`iter_turns`; see there for the semantics.
    """
    turns: list[Turn] = []
    for turn in iter_turns(
        segments,
        spans,
        gap_tolerance_seconds,
        constant_label,
        max_turn_duration_seconds,
    ):
        turns.append(turn.model_copy(update={"index": len(turns)}))
    return turns