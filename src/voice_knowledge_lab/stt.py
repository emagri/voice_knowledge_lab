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
from faster_whisper.vad import VadOptions, get_speech_timestamps

from .audio_io import decode_audio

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
    name = "faster-whisper"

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
                metadata={
                    "detected_language": None,
                    "language_probability": None,
                    "language_used": language,
                },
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
                # Language actually used: the explicitly requested language
                # when one was passed, else the engine-detected language
                # (change fix-stt-empty-and-summary-language).
                "language_used": language
                if language is not None
                else getattr(info, "language", None),
            },
        )


# --- TinyASR engine (optional extra: `uv sync --extra tinyasr`) ---


class TinyAsrUnavailableError(RuntimeError):
    """The TinyASR extra is not installed."""


class TinyAsrConfigError(RuntimeError):
    """TinyASR language/pack or local-file configuration is unusable."""


# Language -> model pack for the shipped TinyASR packs (mirrors the packs
# listed by `tinyasr models`). Languages present in several packs resolve to
# the first entry; the configured pack always wins when it contains the
# language. Unknown languages raise TinyAsrConfigError naming the packs.
_TINYASR_PACK_LANGUAGES: dict[str, tuple[str, ...]] = {
    "am": ("am",),
    "ar": ("ar",),
    "be": ("be",),
    "bg-sr-hr-bs-sl-mk": ("bg", "sr", "hr", "bs", "sl", "mk"),
    "bn": ("bn",),
    "el": ("el",),
    "en-es-it-pt": ("en", "es", "it", "pt"),
    "en-fa": ("en", "fa"),
    "en-km": ("en", "km"),
    "en-ru-uk": ("en", "ru", "uk"),
    "fa": ("fa",),
    "fr-de": ("fr", "de"),
    "gu-bn-pa-si-or-as": ("gu", "bn", "pa", "si", "or", "as"),
    "he": ("he",),
    "hi-mr-ur": ("hi", "mr", "ur"),
    "hu-fi-et": ("hu", "fi", "et"),
    "id-ms": ("id", "ms"),
    "ja": ("ja",),
    "ka-hy": ("ka", "hy"),
    "kk-ky": ("kk", "ky"),
    "ko": ("ko",),
    "ku": ("ku", "ckb", "kmr"),
    "lt-lv": ("lt", "lv"),
    "mn": ("mn",),
    "my": ("my",),
    "nl-sv-no-da-is-af": ("nl", "sv", "no", "nb", "nn", "da", "is", "af"),
    "pl-cs-sk": ("pl", "cs", "sk"),
    "ro-sq": ("ro", "sq"),
    "ta-te-kn-ml": ("ta", "te", "kn", "ml"),
    "tg": ("tg",),
    "th-lo": ("th", "lo"),
    "tk": ("tk",),
    "tr-az": ("tr", "az"),
    "tt-ba": ("tt", "ba"),
    "uz": ("uz",),
    "vi": ("vi",),
    "yue": ("yue",),
    "zh": ("zh",),
}


def _tinyasr_pack_for(language: str, configured_pack: str) -> str:
    """Pack containing ``language``; the configured pack wins when it has it."""
    lang = language.lower()
    if lang in _TINYASR_PACK_LANGUAGES.get(configured_pack, ()):
        return configured_pack
    for pack, langs in _TINYASR_PACK_LANGUAGES.items():
        if lang in langs:
            return pack
    raise TinyAsrConfigError(
        f"no TinyASR model pack known for language {language!r}; "
        f"available packs: {', '.join(sorted(_TINYASR_PACK_LANGUAGES))}"
    )


class TinyAsrEngine:
    """Batch STT via TinyASR (optional extra ``tinyasr``).

    The TinyASR binding auto-detects the language per piece across the model
    pack's languages when no language is requested. When a language is
    explicitly requested (pipeline ``language``) or configured
    (``stt.tinyasr.language``), the engine forces that one language for the
    run and selects the pack containing it. The pack downloads once on first
    use and is cached by the binding; ``stt.tinyasr.local_model_dir`` and
    ``stt.tinyasr.offline`` support air-gapped runs. Outputs the same
    BatchSttResult contract as the faster-whisper engine, so downstream
    stages are engine-agnostic.
    """

    name = "tinyasr"

    def __init__(self, stt_cfg: dict | None = None) -> None:
        stt_cfg = stt_cfg or {}
        try:
            from tinyasr import Model  # noqa: PLC0415 - lazy by design
        except ImportError as exc:
            raise TinyAsrUnavailableError(
                "the TinyASR engine requires the optional extra: "
                "uv sync --extra tinyasr (or uv run --extra tinyasr ...)"
            ) from exc
        self._Model = Model
        tiny_cfg = stt_cfg.get("tinyasr") or {}
        # None (default) means auto-detection across the pack's languages.
        self.language: str | None = tiny_cfg.get("language")
        self._configured_pack: str = tiny_cfg.get("model", "en-es-it-pt")
        self._local_dir: str | None = tiny_cfg.get("local_model_dir")
        self._offline: bool = bool(tiny_cfg.get("offline", False))
        self._threads: int = int(tiny_cfg.get("threads", 1))
        self._model = None
        self._pack: str | None = None

    def _engine_model(self, language: str | None):
        # Auto-detection runs use the configured pack as-is; an explicit
        # language selects the pack containing it.
        pack = (
            self._configured_pack
            if language is None
            else _tinyasr_pack_for(language, self._configured_pack)
        )
        if self._model is None or pack != self._pack:
            if self._local_dir:
                model_path = Path(self._local_dir) / f"{pack}.tzf.gz"
                if not model_path.exists():
                    raise TinyAsrConfigError(
                        f"TinyASR model file not found: {model_path}"
                    )
                vad_path = Path(self._local_dir) / "silero_vad.onnx"
                self._model = self._Model(
                    model_path,
                    vad=vad_path if vad_path.exists() else None,
                    offline=True,
                    threads=self._threads,
                )
            else:
                self._model = self._Model(
                    pack, offline=self._offline, threads=self._threads
                )
            self._pack = pack
        return self._model

    def transcribe(
        self, audio_path: str | Path, language: str | None = None
    ) -> BatchSttResult:
        """Transcribe ``audio_path``; pieces map to segments.

        Forces one language when requested or configured, otherwise lets the
        binding auto-detect per piece across the pack's languages.
        """
        start = time.perf_counter()
        lang = (language or self.language)
        lang = lang.lower() if lang is not None else None
        model = self._engine_model(lang)
        result = model.transcribe(
            str(audio_path), language=lang if lang is not None else None
        )

        segments: list[SttSegment] = []
        words_by_lang: dict[str, int] = {}
        for piece in result.pieces:
            words = [
                WordTiming(
                    word=w.text,
                    start_seconds=float(w.start),
                    end_seconds=float(w.end),
                )
                for w in piece.words
            ]
            # Same join semantics as the binding's text assembly: a word with
            # join=True concatenates onto the previous word without a space.
            text = "".join(
                (" " if i and not w.join else "") + w.text
                for i, w in enumerate(piece.words)
            ).strip()
            if not text or not words:
                continue
            words_by_lang[piece.language] = (
                words_by_lang.get(piece.language, 0) + len(words)
            )
            segments.append(
                SttSegment(
                    start_seconds=words[0].start_seconds,
                    end_seconds=words[-1].end_seconds,
                    text=text,
                    words=words,
                )
            )

        # Language used: the forced language when one was requested/configured;
        # for auto-detection, the language carrying the most recognized words
        # (None when nothing was recognized).
        if lang is not None:
            language_used: str | None = lang
        elif words_by_lang:
            language_used = max(words_by_lang, key=words_by_lang.get)
        else:
            language_used = None

        return BatchSttResult(
            segments=segments,
            elapsed_seconds=time.perf_counter() - start,
            metadata={
                "detected_language": language_used,
                "language_probability": None,
                "language_used": language_used,
            },
        )


STT_ENGINES = ("faster-whisper", "tinyasr")


def build_stt_engine(stt_cfg: dict) -> SpeechToTextEngine | TinyAsrEngine:
    """Build the batch STT engine selected by ``stt.engine`` (default
    ``faster-whisper``). Raises ValueError for an unknown engine name."""
    engine = stt_cfg.get("engine", "faster-whisper")
    if engine == "faster-whisper":
        return SpeechToTextEngine(
            model_size=stt_cfg["model_size"],
            device=stt_cfg["device"],
            compute_type=stt_cfg["compute_type"],
            slice_seconds=stt_cfg.get("slice_seconds", DEFAULT_SLICE_SECONDS),
        )
    if engine == "tinyasr":
        return TinyAsrEngine(stt_cfg)
    raise ValueError(
        f"unknown STT engine {engine!r}; accepted engines: "
        + ", ".join(STT_ENGINES)
    )
