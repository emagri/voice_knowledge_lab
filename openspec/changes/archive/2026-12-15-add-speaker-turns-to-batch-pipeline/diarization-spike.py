"""Task 1.2 spike: run speaker detection on a real multi-speaker recording.

Measures wall-clock time, peak RSS, and detected label count; prints the raw
spans so a voice split across labels can be eyeballed. Run from the repo root:

    .venv/bin/python openspec/changes/add-speaker-turns-to-batch-pipeline/diarization-spike.py <audio> [model]

Default audio/model: data/samples/Patrimoniale.mp3 and
pyannote/speaker-diarization-community-1 (ungated).
"""

import resource
import sys
import time

AUDIO = sys.argv[1] if len(sys.argv) > 1 else "data/samples/Patrimoniale.mp3"
MODEL = (
    sys.argv[2]
    if len(sys.argv) > 2
    else "pyannote/speaker-diarization-community-1"
)

import numpy as np  # noqa: E402
import torch  # noqa: E402
from faster_whisper.audio import decode_audio  # noqa: E402

t0 = time.perf_counter()
from pyannote.audio import Pipeline  # noqa: E402

print(f"import pyannote.audio: {time.perf_counter() - t0:.1f}s")

t0 = time.perf_counter()
pipeline = Pipeline.from_pretrained(MODEL)
print(f"model load ({MODEL}): {time.perf_counter() - t0:.1f}s")

t0 = time.perf_counter()
audio = decode_audio(AUDIO, sampling_rate=16000)
duration = audio.shape[0] / 16000
print(f"decode {AUDIO}: {duration:.1f}s of audio, {time.perf_counter() - t0:.1f}s")

t0 = time.perf_counter()
output = pipeline({"waveform": torch.from_numpy(audio).unsqueeze(0), "sample_rate": 16000})
t_diarize = time.perf_counter() - t0
print(f"diarization: {t_diarize:.1f}s wall-clock ({duration / t_diarize:.2f}x real time)")

peak_rss_mb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
print(f"peak RSS so far: {peak_rss_mb:.0f} MB")

diarization = output.speaker_diarization
labels = sorted({label for _, _, label in diarization.itertracks(yield_label=True)})
print(f"detected labels: {len(labels)} -> {labels}")
print()
print("spans (start_s  end_s  label):")
for turn, _, label in diarization.itertracks(yield_label=True):
    print(f"  {turn.start:8.2f} {turn.end:8.2f}  {label}")