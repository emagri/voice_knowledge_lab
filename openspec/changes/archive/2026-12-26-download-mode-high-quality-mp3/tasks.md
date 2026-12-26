# Tasks

## 1. Parameterize the media resolver

- [x] 1.1 Add `SPEECH_TARGET` (16000 Hz, mono, encoder-default bitrate) and
  `MUSIC_TARGET` (44100 Hz, stereo, 192000 bps) to `media_resolver.py`, give
  `_transcode_to_mp3` a target parameter (resampler layout/rate, explicit
  `stream.bit_rate` when set), and add a `target=SPEECH_TARGET` parameter to
  `resolve_media_to_mp3`; verify `tests/test_media_resolver.py::test_resolve_writes_16k_mono_mp3`
  still passes unchanged (default target preserves today's output).
- [x] 1.2 Add a resolver test that calls `resolve_media_to_mp3` with
  `MUSIC_TARGET` against the existing stereo source fixture and asserts the
  output probes as 44100 Hz, stereo, 192000 bps via PyAV; verify the new test
  passes.

## 2. Wire download mode to the music target

- [x] 2.1 Pass `MUSIC_TARGET` from the `--mode download` branch in `cli.py`
  to `resolve_media_to_mp3`, leaving the pipeline call site on the default;
  verify by inspection that no other call site changed.
- [x] 2.2 Extend the download-mode CLI test (`tests/test_media_cli.py` /
  `tests/test_cli_modes.py`) to probe the saved MP3 and assert 44.1 kHz
  stereo at 192 kbps; verify the test passes and the existing download-mode
  behavior tests (destination naming, `--output` override, local-path
  rejection) still pass.

## 3. Integration verification

- [x] 3.1 Run the full test suite (`python -m pytest tests/ -q`) and
  `openspec validate --strict`; verify zero failures.
