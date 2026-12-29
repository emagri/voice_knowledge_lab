"""Post-hoc manual text cleaning for completed batch runs.

The clean step is an LLM call and can get text wrong (misheard words,
over-edits). A user can restate a turn's text after the fact; the correction
is recorded in ``run_dir/text_edits.json`` as ``{turn_index: text}`` and the
manual-cleaned view ``03_manual_cleaned_turns.json`` is regenerated from the
current cleaned turn list plus the edits — **no transcription, no cleaning,
no LLM calls**. ``01_raw_turns.jsonl`` and ``02_cleaned_turns.json`` stay
untouched as evidence of what the models produced (speaker overrides included,
since ``02`` may already carry them).

Manual-clean is a terminal overlay: applying an edit triggers no downstream
re-processing; the summary and every other artifact stay as produced.

Edits are keyed by turn index (stable across ``01``/``02`` by the cleaning
contract) and scoped to a single run directory. Applying an edit is
idempotent: the edits file is the union of what was recorded before and the
new pairs, and regeneration is deterministic. An edit whose turn index is out
of range, or whose text is empty, is rejected before anything is written.
"""

from __future__ import annotations

import json
from pathlib import Path

from .schemas import Turn
from .speaker_overrides import CorrectionError, load_run_turns

TEXT_EDITS_FILENAME = "text_edits.json"
MANUAL_CLEANED_FILENAME = "03_manual_cleaned_turns.json"


def load_text_edits(run_dir: str | Path) -> dict[str, str]:
    """Existing text edits for a run, or ``{}`` when none were recorded."""
    path = Path(run_dir) / TEXT_EDITS_FILENAME
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not all(
        isinstance(k, str) and isinstance(v, str) for k, v in data.items()
    ):
        raise CorrectionError(f"{path}: expected an object of string pairs")
    return dict(data)


def _validate_edit_key(index: str) -> None:
    if not index.isdigit():
        raise CorrectionError(
            f"edit turn index must be a non-negative integer, got {index!r}"
        )


def merge_text_edits(existing: dict[str, str], edits: dict[str, str]) -> dict[str, str]:
    """Union of previously recorded edits and new ``index=text`` pairs."""
    merged = dict(existing)
    for index, text in edits.items():
        _validate_edit_key(index)
        if not text.strip():
            raise CorrectionError(f"edit for turn {index}: text must not be empty")
        merged[index] = text
    return merged


def validate_edit_indices(edits: dict[str, str], turn_count: int) -> None:
    """Reject edits naming a turn outside ``0..turn_count-1``."""
    for index, text in edits.items():
        position = int(index)
        if position >= turn_count:
            raise CorrectionError(
                f"edit for turn {index} is out of range: the run has "
                f"{turn_count} turn(s) (valid range 0-{turn_count - 1})"
            )


def save_text_edits(run_dir: str | Path, edits: dict[str, str]) -> Path:
    path = Path(run_dir) / TEXT_EDITS_FILENAME
    path.write_text(
        json.dumps(edits, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return path


def apply_text_edits(turns: list[Turn], edits: dict[str, str]) -> list[Turn]:
    """Swap edited turns' text (single pass; only ``text`` changes).

    Edits are keyed by turn index, which is the turn's position in the list
    (stable by the cleaning contract); positions are used defensively here.
    """
    if not edits:
        return [turn.model_copy() for turn in turns]
    return [
        turn.model_copy(update={"text": edits[str(position)]})
        if str(position) in edits
        else turn.model_copy()
        for position, turn in enumerate(turns)
    ]


def regenerate_manual_cleaned_turns(
    run_dir: str | Path, edits: dict[str, str] | None = None
) -> tuple[list[Turn], dict[str, str]]:
    """Regenerate the manual-cleaned view for a run.

    Reads the current cleaned turn list (which may already carry speaker
    merges; falls back to the raw turns when no cleaned list exists yet),
    swaps in the edited text, and returns ``(manual_turns, edits)``. Only
    ``text`` differs from the source list; speaker labels, timestamps and
    turn order are preserved. Nothing is written; the caller persists the
    result. No model calls happen anywhere in here.
    """
    raw_turns, cleaned_turns = load_run_turns(run_dir)
    if edits is None:
        edits = load_text_edits(run_dir)
    source = cleaned_turns if cleaned_turns else raw_turns
    if cleaned_turns and len(cleaned_turns) != len(raw_turns):
        raise CorrectionError(
            f"cleaned turn count ({len(cleaned_turns)}) does not match raw turn "
            f"count ({len(raw_turns)}); run directory looks inconsistent"
        )
    validate_edit_indices(edits, len(source))
    manual = apply_text_edits(source, edits)
    # Renumber defensively (edits never change the count or order).
    return [
        turn.model_copy(update={"index": position})
        for position, turn in enumerate(manual)
    ], edits


def apply_manual_clean(
    run_dir: str | Path, edits: dict[str, str]
) -> tuple[list[Turn], dict[str, str]]:
    """Merge ``edits`` into the run's text edits, rewrite both artifacts.

    Writes ``text_edits.json`` and ``03_manual_cleaned_turns.json``. The run
    and the merged edits are validated before anything is written, so a
    rejected edit leaves no trace. Idempotent: applying the same edits twice
    leaves both files unchanged.
    """
    run_dir = Path(run_dir)
    existing = load_text_edits(run_dir)
    merged = merge_text_edits(existing, edits)
    # Validate the run and the merge (indices, empty text) before writing.
    manual_turns, merged = regenerate_manual_cleaned_turns(run_dir, edits=merged)
    save_text_edits(run_dir, merged)
    (run_dir / MANUAL_CLEANED_FILENAME).write_text(
        json.dumps([turn.model_dump() for turn in manual_turns], indent=2) + "\n",
        encoding="utf-8",
    )
    return manual_turns, merged