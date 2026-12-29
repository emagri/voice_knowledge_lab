"""Tests for the in-house audio decoder (audio_io.decode_audio)."""

import inspect
import math
import struct
import tempfile
import unittest
import wave
from pathlib import Path

import numpy as np

from voice_knowledge_lab import audio_io, diarizer, stt


def _make_stereo_sine_wav(path: Path, seconds: float = 1.0, rate: int = 44100,
                          freq: float = 440.0) -> None:
    """Write a 16-bit stereo WAV with a sine left channel and silence right."""
    n = int(seconds * rate)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(rate)
        frames = bytearray()
        for i in range(n):
            left = int(0.5 * 32767 * math.sin(2 * math.pi * freq * i / rate))
            frames += struct.pack("<hh", left, 0)
        w.writeframes(bytes(frames))


class TestDecodeAudio(unittest.TestCase):
    def test_decodes_to_16k_mono_float32(self):
        with tempfile.TemporaryDirectory() as tmp:
            wav_path = Path(tmp) / "tone.wav"
            _make_stereo_sine_wav(wav_path)

            audio = audio_io.decode_audio(wav_path, sampling_rate=16000)

        self.assertEqual(audio.dtype, np.float32)
        self.assertEqual(audio.ndim, 1)
        # ~1 s of audio resampled to 16 kHz (resampling actually happened:
        # an unresampled 44.1 kHz decode would be ~44100 samples).
        self.assertAlmostEqual(len(audio), 16000, delta=16000 * 0.02)
        self.assertLessEqual(float(np.max(np.abs(audio))), 1.0)
        self.assertGreater(float(np.max(np.abs(audio))), 0.1)

    def test_resampled_frequency_content(self):
        with tempfile.TemporaryDirectory() as tmp:
            wav_path = Path(tmp) / "tone.wav"
            _make_stereo_sine_wav(wav_path, freq=440.0)
            audio = audio_io.decode_audio(wav_path, sampling_rate=16000)

        centered = audio - audio.mean()
        sign_changes = int(np.sum(np.diff(np.sign(centered)) != 0))
        # ~2 zero crossings per 440 Hz period; loose bounds tolerate resampling.
        self.assertGreater(sign_changes, 700)
        self.assertLess(sign_changes, 1100)

    def test_mono_mixdown_of_stereo(self):
        with tempfile.TemporaryDirectory() as tmp:
            wav_path = Path(tmp) / "stereo.wav"
            _make_stereo_sine_wav(wav_path)
            audio = audio_io.decode_audio(wav_path, sampling_rate=16000)
            # Left peaks at 0.5, right is silence: mono mix peaks at ~0.25.
            # Without mix-down (interleaved flatten) the peak would be 0.5.
            peak = float(np.max(np.abs(audio)))
            self.assertGreater(peak, 0.2)
            self.assertLess(peak, 0.3)


class TestNoFasterWhisperAudioImport(unittest.TestCase):
    def test_stt_does_not_import_faster_whisper_audio(self):
        source = inspect.getsource(stt)
        self.assertNotIn("faster_whisper.audio", source)

    def test_diarizer_does_not_import_faster_whisper_audio(self):
        source = inspect.getsource(diarizer)
        self.assertNotIn("faster_whisper.audio", source)


if __name__ == "__main__":
    unittest.main()
