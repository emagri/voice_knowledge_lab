# Word-level speaker-change splitting — verification (task 11.4)

Re-ran the batch pipeline on `data/samples/Il_brumale_Carduccian_Dannunziano.mp3`
(749 s, two voices, `diarization.enabled: true`) after implementing design
decision 9 (word-timestamp splitting at speaker changes + more-specific-span
tie-break).

## Runs compared

| Run | Code | Turns | Straddling turns* | Median turn | Max turn |
|---|---|---|---|---|---|
| `20261214_233928` | before splitting | 46 | 36 | 12.2 s | 63.1 s |
| `20261215_013344` | splitting, first-seen tie-break | 54 | 27 | 10.2 s | 64.1 s |
| `20261215_022025` | splitting + specific-span tie-break | **63** | 32 | **8.3 s** | 64.1 s |

\* "Straddling" = a turn whose time range overlaps diarizer spans of more than
one label by >0.3 s. A crude geometric metric: it also counts nested outer
hypotheses and flicker spans that merely touch a turn. See the structural
argument below.

Intermediate-run note: the first splitting run (013344) still flattened the
reported window because pyannote emits **nested refinement hypotheses** (a
long span containing a short span of another label); equal overlaps tied to
the first-seen span, letting the outer hypothesis swallow the inner one. The
tie-break now prefers the more specific (shorter) span — implemented in
`turns._best_span_label`, covered by `test_nested_spans_tie_breaks_to_specific_span`.

## The reported case (turn at 23.57–34.01 s in the original run)

Before: one 10.4 s turn, `SPEAKER_03`, containing a whole exchange:
`L'equipaggio vi augura buon ascolto, fazzoli! Dica! Ma buon Natale! No, no. ...`

After (run 022025):

```
[3]  23.97- 29.13  SPEAKER_03: L'equipaggio vi augura buon ascolto, fazzoli! Dica! Ma buon ...
[4]  29.37- 29.99  SPEAKER_02: No, no.
[5]  30.05- 31.01  SPEAKER_03: Buon Natale, fazzoli!
[6]  31.05- 33.47  SPEAKER_02: La prego, no. È un rida. È tornato. ...
[7]  33.51- 34.23  SPEAKER_03: È quasi Natale.
```

## Structural guarantee

After splitting, every turn is single-label **by construction**: the splitter
partitions each segment's words into label groups, and turn merging only joins
pieces carrying the same label. The remaining "straddling" count (32 by the
crude metric; 11 with >1 s secondary overlap) is span geometry — nested outer
hypotheses and sub-second flicker spans touching turn edges — not mixed text.
What cannot be fixed structurally is diarizer *quality*: a voice split across
labels (the spike's 4-labels-for-2-voices) still needs the overrides pass, and
a missed speaker change still yields one merged turn.

## Timings (run 022025)

- STT with word timestamps: 188.4 s (previous runs: 220.8 s / 128.6 s — the
  variance is machine load; word alignment adds no systematic cost here)
- Diarization: 453.1 s (warm cache, consistent with the 521 s / 453 s pair)
- Cleaning: 320.8 s; summarization: 101.9 s
- Attribution preserved through cleaning: 63 raw turns = 63 cleaned turns,
  every turn keeps its speaker and start time