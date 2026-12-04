from pathlib import Path
import time
from faster_whisper import WhisperModel
from .schemas import StepResult


class SpeechToTextEngine:
    def __init__(self, model_size: str = "base", device: str = "cpu", compute_type: str = "int8") -> None:
        self.model = WhisperModel(model_size, device=device, compute_type=compute_type)

    def transcribe(self, audio_path: str | Path, language: str | None = None) -> StepResult:
        start = time.perf_counter()
        segments, info = self.model.transcribe(str(audio_path), language=language, vad_filter=True)
        text = " ".join(seg.text.strip() for seg in segments if seg.text.strip()).strip()
        elapsed = time.perf_counter() - start
        return StepResult(
            step_name="stt",
            content=text,
            elapsed_seconds=elapsed,
            metadata={
                "detected_language": info.language,
                "language_probability": round(info.language_probability, 4),
            },
        )