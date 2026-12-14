"""Post-hoc speaker correction for completed batch runs.

A user can state that two speaker values in a run refer to the same person
(e.g. the diarizer split one voice across two labels). The correction is
recorded in ``run_dir/speaker_overrides.json`` as ``{old_speaker:
canonical_speaker}`` and the cleaned turn list is regenerated from the run's
raw turns plus the overrides — **no transcription, no diarization, no LLM
calls**. ``01_raw_turns.jsonl`` and ``diarization.json`` stay untouched as
evidence of what the models produced.

Overrides are scoped to a single run directory: a detected label in one run
has no relationship to the same label in another.

Applying a correction is idempotent: the overrides file is the union of what
was recorded before and the new pairs, and regeneration is deterministic.
(Keep values canonical — do not chain overrides, e.g. prefer ``{A: C}`` over
``{A: B, B: C}``.)
"""

from __future__ import annotations

import json
from pathlib import Path

from .schemas import Turn

OVERRIDES_FILENAME = "speaker_overrides.json"
RAW_TURNS_FILENAME = "01_raw_turns.jsonl"
CLEANED_TURNS_FILENAME = "02_cleaned_turns.json"


class CorrectionError(RuntimeError):
    """The run directory does not hold a correctable run."""


def _read_jsonl(path: Path) -> list[dict]:
    lines = path.read_text(encoding="utf-8").strip().splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def load_run_turns(run_dir: str | Path) -> tuple[list[Turn], list[Turn]]:
    """Return ``(raw_turns, cleaned_turns)`` for a run directory.

    ``cleaned_turns`` is ``[]`` when ``02_cleaned_turns.json`` is absent (a
    run that failed before cleaning); raw turns must exist.
    """
    run_dir = Path(run_dir)
    raw_path = run_dir / RAW_TURNS_FILENAME
    if not raw_path.exists():
        raise CorrectionError(f"{raw_path} not found: not a completed batch run")
    raw_turns = [Turn.model_validate(item) for item in _read_jsonl(raw_path)]
    cleaned_path = run_dir / CLEANED_TURNS_FILENAME
    cleaned_turns: list[Turn] = []
    if cleaned_path.exists():
        cleaned_turns = [
            Turn.model_validate(item)
            for item in json.loads(cleaned_path.read_text(encoding="utf-8"))
        ]
    return raw_turns, cleaned_turns


def load_overrides(run_dir: str | Path) -> dict[str, str]:
    """Existing overrides for a run, or ``{}`` when none were recorded."""
    path = Path(run_dir) / OVERRIDES_FILENAME
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not all(
        isinstance(k, str) and isinstance(v, str) for k, v in data.items()
    ):
        raise CorrectionError(f"{path}: expected an object of string pairs")
    return dict(data)


def merge_overrides(existing: dict[str, str], pairs: dict[str, str]) -> dict[str, str]:
    """Union of previously recorded overrides and new ``old=canonical`` pairs."""
    merged = dict(existing)
    for old, canonical in pairs.items():
        if not old or not canonical:
            raise CorrectionError("override keys and values must be non-empty strings")
        if old == canonical:
            raise CorrectionError(
                f"override '{old}' maps a speaker to itself; nothing to merge"
            )
        merged[old] = canonical
    return merged


def save_overrides(run_dir: str | Path, overrides: dict[str, str]) -> Path:
    path = Path(run_dir) / OVERRIDES_FILENAME
    path.write_text(
        json.dumps(overrides, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return path


def apply_overrides(turns: list[Turn], overrides: dict[str, str]) -> list[Turn]:
    """Remap turn speakers through ``overrides`` (single pass per turn)."""
    if not overrides:
        return [turn.model_copy() for turn in turns]
    return [
        turn.model_copy(update={"speaker": overrides.get(turn.speaker, turn.speaker)})
        for turn in turns
    ]


def regenerate_cleaned_turns(
    run_dir: str | Path, overrides: dict[str, str] | None = None
) -> tuple[list[Turn], dict[str, str]]:
    """Regenerate the corrected cleaned turn list for a run.

    Reads the raw turns and the overrides (the recorded ones, or ``overrides``
    when supplied), remaps the cleaned turns' speakers (falling back to the
    raw turns' text when no cleaned list exists yet), and returns
    ``(corrected_turns, overrides)``. Nothing is written; the caller persists
    the result. No model calls happen anywhere in here.
    """
    raw_turns, cleaned_turns = load_run_turns(run_dir)
    if overrides is None:
        overrides = load_overrides(run_dir)
    source = cleaned_turns if cleaned_turns else raw_turns
    if cleaned_turns and len(cleaned_turns) != len(raw_turns):
        raise CorrectionError(
            f"cleaned turn count ({len(cleaned_turns)}) does not match raw turn "
            f"count ({len(raw_turns)}); run directory looks inconsistent"
        )
    corrected = apply_overrides(source, overrides)
    # Renumber defensively (overrides never change the count or order).
    return [
        turn.model_copy(update={"index": position})
        for position, turn in enumerate(corrected)
    ], overrides


def apply_corrections(
    run_dir: str | Path, pairs: dict[str, str]
) -> tuple[list[Turn], dict[str, str]]:
    """Merge ``pairs`` into the run's overrides, rewrite both artifacts.

    Writes ``speaker_overrides.json`` and rewrites ``02_cleaned_turns.json``
    with the corrected turn list. Idempotent: applying the same pairs twice
    leaves both files unchanged.
    """
    run_dir = Path(run_dir)
    existing = load_overrides(run_dir)
    overrides = merge_overrides(existing, pairs)
    # Validate the run and the merge before writing anything.
    corrected, overrides = regenerate_cleaned_turns(run_dir, overrides=overrides)
    save_overrides(run_dir, overrides)
    (run_dir / CLEANED_TURNS_FILENAME).write_text(
        json.dumps([turn.model_dump() for turn in corrected], indent=2) + "\n",
        encoding="utf-8",
    )
    return corrected, overrides