"""Optional speaker diarization pass (batch pipeline).

Runs the pyannote diarization pipeline over the decoded audio and returns
time spans with voice labels. ``pyannote.audio`` and ``torch`` are imported
**lazily inside** :func:`run_diarization`, so ``diarization.enabled: false``
never touches them and the test suite runs without the heavy dependencies.

Any failure to produce spans (missing extra, missing/expired HF token, gated
repo not accepted, model error) raises :class:`DiarizationUnavailableError`.
The pipeline treats that as a degradation signal — it completes the run with a
constant speaker label and records the failure — it never aborts (see the
batch-pipeline spec: "Diarization failure degrades rather than aborts").
"""

from __future__ import annotations

from pathlib import Path

from .schemas import SpeakerSpan

DEFAULT_DIARIZATION_MODEL = "pyannote/speaker-diarization-community-1"
DIARIZATION_SAMPLING_RATE = 16000


class DiarizationUnavailableError(RuntimeError):
    """Diarization was requested but could not be performed.

    Carries a human-readable ``reason`` for ``run_summary.json``.
    """

    def __init__(self, reason: str) -> None:
        self.reason = reason
        super().__init__(reason)


def run_diarization(
    audio_path: str | Path,
    model_id: str = DEFAULT_DIARIZATION_MODEL,
    token: str | None = None,
) -> list[SpeakerSpan]:
    """Produce speaker spans for ``audio_path``.

    ``token`` defaults to the environment/cached Hugging Face credential
    (``HF_TOKEN`` / ``~/.cache/huggingface/token``); pass ``None`` to use it.

    Raises :class:`DiarizationUnavailableError` when the dependencies, the
    credential, or the model cannot produce spans.
    """
    from .audio_io import decode_audio  # core dependency, light import

    try:
        import torch  # noqa: PLC0415 - lazy by design (see module docstring)
        from pyannote.audio import Pipeline
    except ImportError as exc:
        raise DiarizationUnavailableError(
            f"diarization dependencies unavailable: {exc}"
        ) from exc

    try:
        audio = decode_audio(audio_path, sampling_rate=DIARIZATION_SAMPLING_RATE)
        pipeline = Pipeline.from_pretrained(model_id, token=token)
        output = pipeline(
            {
                "waveform": torch.from_numpy(audio).unsqueeze(0),
                "sample_rate": DIARIZATION_SAMPLING_RATE,
            }
        )
    except Exception as exc:  # noqa: BLE001 - all failures degrade, see docstring
        raise DiarizationUnavailableError(f"diarization failed: {exc}") from exc

    spans: list[SpeakerSpan] = []
    for turn, _, label in output.speaker_diarization.itertracks(yield_label=True):
        spans.append(
            SpeakerSpan(
                start_seconds=float(turn.start),
                end_seconds=float(turn.end),
                label=str(label),
            )
        )
    return spans