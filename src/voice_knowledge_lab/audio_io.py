"""In-house audio decoding.

Decodes audio files to mono float32 samples in [-1, 1] at a target sample
rate, matching ``faster_whisper.audio.decode_audio`` semantics (s16 resample
to mono, invalid frames skipped) without importing faster-whisper: its
decoder passes ``metadata_errors`` to ``av.open``, an argument removed in
av 19, which the TinyASR extra requires (change add-stt-engine-selection).
Keeping decoding here leaves faster-whisper untouched by ``av`` at runtime.
"""

import gc
import io
from pathlib import Path

import av
import numpy as np


def decode_audio(input_file: str | Path, sampling_rate: int = 16000) -> np.ndarray:
    """Decode ``input_file`` to a flat float32 array of mono samples in [-1, 1].

    Resamples to ``sampling_rate`` (default 16 kHz) and mixes down to mono.
    An unreadable or empty audio stream yields an empty array.
    """
    resampler = av.audio.resampler.AudioResampler(
        format="s16", layout="mono", rate=sampling_rate
    )

    raw_buffer = io.BytesIO()
    dtype = None

    with av.open(str(input_file), mode="r") as container:
        for frame in container.decode(audio=0):
            if frame is None:
                continue  # skip invalid frames, as faster-whisper does
            for resampled in resampler.resample(frame):
                array = resampled.to_ndarray()
                dtype = array.dtype
                raw_buffer.write(array.tobytes())

    # Resampler-held objects are not freed until the GC runs (see
    # https://github.com/SYSTRAN/faster-whisper/issues/390).
    del resampler
    gc.collect()

    if dtype is None:
        return np.zeros(0, dtype=np.float32)

    audio = np.frombuffer(raw_buffer.getbuffer(), dtype=dtype)
    # Convert s16 back to f32.
    return audio.astype(np.float32) / 32768.0
