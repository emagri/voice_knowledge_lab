"""Batch speech-to-text with slice-local feature normalization.

faster-whisper's whole-file ``vad_filter=True`` path concatenates every detected
speech region into a single array and normalizes the log-mel spectrogram against
the **global** maximum of that array (``log_spec.max() - 8.0`` floor). On long
dynamic recordings a loud passage minutes away therefore flattens quiet passages
(e.g. a soft-spoken preamble), and the decoder silently drops them — no error, no
warning. See ``openspec/changes/harden-batch-pipeline/stt-preamble-loss-diagnosis.md``.

To keep normalization local, :meth:`SpeechToTextEngine.transcribe` decodes the file
once and transcribes it in slices of at most ``slice_seconds``. Slice boundaries are
snapped to the midpoint of the nearest VAD silence gap (within a small search
window), so no word is ever split across a slice and no overlap/dedup machinery is
needed. Each slice is an independent ``model.transcribe`` call: its own feature
normalization, its own VAD filtering (same gentle ``min_silence_duration_ms=2000``
behavior as before) and its own temperature fallback. Files shorter than one slice
take a single call, identical to the previous whole-file behavior.

The streaming pipeline is unaffected: it transcribes ≤30s chunks independently via
the raw model (``SpeechToTextEngine(...).model``).
"""

from pathlib import Path
import time

from faster_whisper import WhisperModel
from faster_whisper.audio import decode_audio
from faster_whisper.vad import VadOptions, get_speech_timestamps

from .schemas import BatchSttResult, SttSegment, WordTiming

DEFAULT_SLICE_SECONDS = 180.0
SAMPLING_RATE = 16000

# Boundary snapping: search for a VAD silence gap this close to each target cut.
CUT_SEARCH_WINDOW_SECONDS = 8.0
# VAD options for the cut-point pass only (find silences, not for transcription).
CUT_VAD_MIN_SILENCE_MS = 160


def _slice_boundaries(
    audio, slice_seconds: float, sampling_rate: int = SAMPLING_RATE
) -> list[int]:
    """Return sample indices splitting ``audio`` into slices of ~``slice_seconds``.

    Internal boundaries are snapped to the midpoint of the nearest VAD silence gap
    within ``CUT_SEARCH_WINDOW_SECONDS`` of the target; when no gap is nearby the
    exact target is used. Always starts with 0 and ends with ``len(audio)``.
    """
    total = int(audio.shape[0])
    if total / sampling_rate <= slice_seconds:
        return [0, total]

    regions = get_speech_timestamps(
        audio,
        VadOptions(min_silence_duration_ms=CUT_VAD_MIN_SILENCE_MS),
        sampling_rate=sampling_rate,
    )

    # Silence gaps between (and around) the detected speech regions.
    gaps: list[tuple[int, int]] = []
    previous_end = 0
    for region in regions:
        if region["start"] > previous_end:
            gaps.append((previous_end, int(region["start"])))
        previous_end = max(previous_end, int(region["end"]))
    if total > previous_end:
        gaps.append((previous_end, total))

    window = int(CUT_SEARCH_WINDOW_SECONDS * sampling_rate)
    step = int(slice_seconds * sampling_rate)
    boundaries = [0]
    target = step
    while target < total:
        best_cut = target  # fallback: exact target when no gap is nearby
        best_distance: int | None = None
        for gap_start, gap_end in gaps:
            midpoint = (gap_start + gap_end) // 2
            distance = abs(midpoint - target)
            if distance > window:
                continue
            if best_distance is None or distance < best_distance:
                best_distance = distance
                best_cut = midpoint
        if best_cut > boundaries[-1]:
            boundaries.append(best_cut)
        target += step
    boundaries.append(total)
    return boundaries


class SpeechToTextEngine:
    def __init__(
        self,
        model_size: str = "base",
        device: str = "cpu",
        compute_type: str = "int8",
        slice_seconds: float = DEFAULT_SLICE_SECONDS,
    ) -> None:
        self.model = WhisperModel(model_size, device=device, compute_type=compute_type)
        self.slice_seconds = slice_seconds

    def transcribe(
        self, audio_path: str | Path, language: str | None = None
    ) -> BatchSttResult:
        """Transcribe an audio file, slicing long inputs for local normalization.

        Returns whisper segments with **absolute** offsets in the source
        recording (each slice's start offset is added back), instead of joining
        the text into a single string — turn formation downstream needs the
        timing. ``language`` is passed through to faster-whisper; when ``None``
        each slice detects the language on its own (same audio characteristics
        within a file).
        """
        start = time.perf_counter()
        audio = decode_audio(audio_path, sampling_rate=SAMPLING_RATE)
        if audio.shape[0] == 0:
            return BatchSttResult(
                segments=[],
                elapsed_seconds=time.perf_counter() - start,
                metadata={"detected_language": None, "language_probability": None},
            )

        boundaries = _slice_boundaries(audio, self.slice_seconds, SAMPLING_RATE)
        segments: list[SttSegment] = []
        info = None
        for begin, end in zip(boundaries[:-1], boundaries[1:]):
            if end <= begin:
                continue
            slice_segments, slice_info = self.model.transcribe(
                audio[begin:end], language=language, vad_filter=True, word_timestamps=True
            )
            if info is None:
                info = slice_info
            offset = begin / SAMPLING_RATE
            for segment in slice_segments:
                text = segment.text.strip()
                if text:
                    words = [
                        WordTiming(
                            word=w.word,
                            start_seconds=offset + float(w.start),
                            end_seconds=offset + float(w.end),
                        )
                        for w in (getattr(segment, "words", None) or [])
                    ]
                    segments.append(
                        SttSegment(
                            start_seconds=offset + float(segment.start),
                            end_seconds=offset + float(segment.end),
                            text=text,
                            words=words,
                        )
                    )

        return BatchSttResult(
            segments=segments,
            elapsed_seconds=time.perf_counter() - start,
            metadata={
                "detected_language": getattr(info, "language", None),
                "language_probability": round(info.language_probability, 4)
                if info is not None
                else None,
            },
        )
