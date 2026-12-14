"""Participant roster handling for the batch pipeline.

A roster is an optional JSON file naming the participants of a recording.
Names are matched to detected speaker labels **in order of first appearance
in the audio** — the roster is a hint, never a constraint: the number of names
is never validated against the number of detected labels, and a mismatch
produces no error (see the speaker-turns spec). A roster supplied while
detection is disabled is accepted and ignored, because no voice analysis was
performed to attribute names.
"""

from __future__ import annotations

import json
from pathlib import Path

from .schemas import SpeakerAttribution, SpeakerRoster, SpeakerSpan
from .turns import CONSTANT_SPEAKER_LABEL


def load_roster(path: str | Path | None) -> SpeakerRoster | None:
    """Load a roster JSON file.

    Accepts either ``{"names": [...]}`` or a bare JSON list of names.
    Returns ``None`` when ``path`` is ``None`` (no roster supplied). A
    malformed file raises ``ValueError`` — a broken roster is a caller error,
    not a run-time degradation.
    """
    if path is None:
        return None
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(data, dict):
        names = data.get("names", [])
    elif isinstance(data, list):
        names = data
    else:
        raise ValueError(f"roster file {path!r}: expected an object or a list of names")
    if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
        raise ValueError(f"roster file {path!r}: 'names' must be a list of strings")
    return SpeakerRoster(names=list(names))


def labels_in_order(spans: list[SpeakerSpan]) -> list[str]:
    """Detected labels in order of first appearance in the audio."""
    order: list[str] = []
    for span in sorted(spans, key=lambda s: s.start_seconds):
        if span.label not in order:
            order.append(span.label)
    return order


def resolve_label_to_name(
    labels: list[str], roster: SpeakerRoster | None
) -> dict[str, str]:
    """Map detected labels to roster names by order of first appearance.

    ``labels`` must already be in first-appearance order (see
    :func:`labels_in_order`). With no roster, every label maps to itself.
    Labels beyond the roster length keep their detected label; extra roster
    names are ignored. Mismatches never raise.
    """
    if roster is None or not roster.names:
        return {label: label for label in labels}
    mapping: dict[str, str] = {}
    for position, label in enumerate(labels):
        if position < len(roster.names):
            mapping[label] = roster.names[position]
        else:
            mapping[label] = label
    return mapping


def build_attribution(
    detection_status: str,
    spans: list[SpeakerSpan] | None,
    roster: SpeakerRoster | None,
    failure_reason: str | None = None,
) -> SpeakerAttribution:
    """Build the run's :class:`SpeakerAttribution` record.

    ``detection_status`` is ``"ok"`` (diarization ran), ``"disabled"`` (off by
    configuration) or ``"unavailable"`` (enabled but failed; the run degraded
    to the constant label). A roster is only consulted when detection ran:
    with no voice analysis there is nothing to attribute names to, so a
    supplied roster is accepted and ignored.
    """
    if detection_status == "ok":
        labels = labels_in_order(spans or [])
        return SpeakerAttribution(
            detection_enabled=True,
            detection_status="ok",
            label_to_name=resolve_label_to_name(labels, roster),
            detected_label_count=len(labels),
        )
    return SpeakerAttribution(
        detection_enabled=detection_status == "unavailable",
        detection_status=detection_status,
        label_to_name={CONSTANT_SPEAKER_LABEL: CONSTANT_SPEAKER_LABEL},
        detected_label_count=0,
        failure_reason=failure_reason,
    )