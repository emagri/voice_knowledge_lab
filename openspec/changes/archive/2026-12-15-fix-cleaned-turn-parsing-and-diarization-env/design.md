# Design

## Context

See proposal.md — Why. The failure was reproduced deterministically: a single oversized turn (11,880 chars) is sent as `[0] <text>`; Qwen3.5-4B responds `[0] <cleaned text>` (echoing the numbering instead of returning a JSON array); `parse_json_array`'s bracket regex extracts `[0]`, `json.loads` yields `[0]`, items are coerced with `str()` to `["0"]`, and `repair_against_input` accepts `"0"` because it is non-empty. The model's actual cleaned output (11,930 chars) was discarded.

Constraints that shape the approach:

- The batch cleaner's contract is "numbered turns in, JSON array out, index-repaired" (`cleaner.clean_turns`); the index-repair invariant (turn count/labels/times survive the call) must not regress.
- The diarization extra (`pyannote.audio`, `torch`, ~1–2 GB) stays optional; the default install and test suite must never import it.
- Turn formation currently splits only at silences > `turns.gap_tolerance_seconds` or speaker-label changes; continuous audio (all gaps ≤ 2.0 s) collapses into one turn.
- Tests are stdlib `unittest` with STT/LLM faked; the real-model path is only covered by e2e runs.

## Goals / Non-Goals

**Goals:**

- A malformed or implausible cleaning response degrades to the raw turn text plus a metadata flag — never to placeholder content.
- Salvage model work when possible: an echoed numbered response is recovered as cleaned text rather than discarded.
- Continuous recordings produce bounded turns even without speaker detection, so the oversized-single-turn case stops arising.
- The diarization extra survives environment re-syncs via documented invocation.

**Non-Goals:**

- No change to the diarizer, its degradation path (already correct), or model weights handling.
- No change to the streaming pipeline or to run artifact file formats (only an additive metadata flag).
- No splitting of individual STT segments (the "a segment is never split" invariant holds).

## Decisions

### 1. Two-layer rejection in the cleaner (parse layer + repair layer)

- **Parse layer**: `parse_json_array` accepts a parsed list only if **every** item is a string. A response that parses to `[0]` (numbers) is treated as unparseable (`None`), not coerced with `str()`.
  - *Alternative considered*: reject only at the repair layer. Rejected — the coercion at parse time is what launders `[0]` into a plausible-looking string; fixing it at the source is simpler and covers all callers.
- **Repair layer**: `repair_against_input` additionally applies a per-turn plausibility check: a candidate string is rejected when it is numeric-only, or when the raw turn is long (≥ 200 chars) and the candidate is shorter than `max(20 chars, 10% of raw length)`. Rejected candidates fall back to the raw turn text.
  - *Alternative considered*: a single global length check on the whole response. Rejected — per-turn checking aligns with the index-repair contract and keeps partial salvage working when one entry of a multi-turn array is bad.

Rationale: defense in depth. Either layer alone would have prevented the observed `"0"`; both together also cover future parser regressions and other malformed responses (truncated JSON, prose-only answers — the latter already degrade to raw text today).

Flagged turns are recorded in step metadata (`implausible_cleaned_turns` count alongside the existing `unparseable_chunks`) so degradation is observable in `run_summary.json` without changing artifact formats.

### 2. Recovery parsing for the echoed numbered format

Add a recovery path tried after JSON parsing fails: split the response on the line-anchored numbering markers and treat the text following each marker as the cleaned string for that turn index.

- *Alternative considered*: only change the prompt format and rely on rejection + raw fallback. Rejected as the sole measure — the replay showed the model does produce a complete, correct cleaning in the echoed format; recovery salvages that work instead of downgrading to raw text. Prompt change alone also does not guarantee the model won't echo some other non-JSON shape.
- *Alternative considered*: ask the model for JSONL instead of a JSON array. Rejected — a larger prompt-contract change with no guarantee of better compliance from small models; the recovery path is format-agnostic enough.

The recovery path is strict: markers must match the prompt's numbering exactly and appear in ascending order from 0; anything else falls through to raw-text fallback.

### 3. Turn-duration cap in `iter_turns`

Add `turns.max_turn_duration_seconds` (default **120 s**): while merging segments, start a new turn when adding the next segment would push the current turn past the cap — i.e., the turn breaks at the last segment boundary within the cap. Applies regardless of whether diarization ran; the cap splits on time, not speaker labels.

- A single segment longer than the cap still becomes one turn (segment-never-split invariant; whisper segments are seconds long, so this is rare).
- *Alternative considered*: split oversized turns by sentence within the turn text after the fact. Rejected — loses precise timestamps and duplicates splitting logic that `iter_turns` already owns.
- *Alternative considered*: raise `gap_tolerance_seconds` instead. Rejected — it would coalesce more, the opposite of the goal, and cannot split a turn that has no qualifying gap at all.

Default rationale: 120 s of Italian speech ≈ 1,500–2,000 chars, safely under the 2,000-token chunk budget (~6,000 chars), so three-to-four turns fit one cleaning group. The value is config-tunable.

### 4. Documentation: re-sync-safe diarization invocation

README changes (no code):

- Run commands use `uv run --extra diarization voice-knowledge-lab ...` — verified on uv 0.13.7 that `uv run --extra` guarantees the packages at run time, and that plain `uv run` does not strip them.
- A warning that a bare `uv sync` is an exact sync and removes the diarization extra, so `uv sync --extra diarization` must be repeated (or use `uv run --extra` exclusively).
- *Alternative considered*: make `diarization` a default dependency. Rejected — forces ~1–2 GB of torch on every install and every test run for an optional feature.
- *Alternative considered*: ship a wrapper script/Makefile. Rejected for now — docs suffice; can be revisited if the footgun bites again.

## Risks / Trade-offs

- [Plausibility guard rejects a legitimate short cleaning] → the ratio check only applies to raw turns ≥ 200 chars and keeps a 20-char floor; every rejection falls back to raw text (never worse than today's behavior) and is flagged in metadata.
- [Recovery parser misinterprets text that contains numbering-like markers] → markers are line-anchored, must match the prompt's exact format, and must ascend from 0; a mismatch falls through to raw-text fallback, which is safe.
- [Turn cap changes output structure for continuous recordings (more, shorter turns)] → intended behavior change, captured in the `speaker-turns` spec delta; downstream cleaning/summarizing only sees more turns, which the existing chunking already handles.
- [Model behavior varies across servers/models; heuristics may not cover a new malformed shape] → the raw-text fallback is the guaranteed floor: the worst case regresses to "uncleaned but intact", which is strictly better than the current silent data loss.
- [`uv run --extra` docs drift if uv changes sync semantics] → the warning names the exact behavior (exact sync) rather than only the command, so readers can re-derive the fix.

## Migration Plan

No data migration: existing run directories are untouched; new runs simply produce more turns on continuous audio and never `"0"`. Rollback is a revert of the code/doc commits — no state to unwind. The `config/pipeline_diarization.yaml` added for the failing runs stays valid (new `turns.max_turn_duration_seconds` key is optional with a default).

## Open Questions

- None that block this change. The 120 s default and the 10%/20-char plausibility thresholds are tunable constants; if real-world runs show false rejections, adjust the constants (design-internal, no spec change).