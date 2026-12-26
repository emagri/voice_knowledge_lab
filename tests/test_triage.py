"""Unit tests for input triage (triage.py, change generalized-text-input).

Local files are sniffed by extension then magic bytes; URLs are probed with
yt-dlp metadata (stubbed here) and, when not media, fetched with a bounded
plain-HTTP GET (stubbed here) whose content decides the text tier.
"""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

import httpx

from voice_knowledge_lab.triage import (
    TriageError,
    triage,
    triage_local_file,
    triage_url,
)


class _FakeResponse:
    def __init__(self, body: bytes, content_type: str):
        self._body = body
        self.headers = {"content-type": content_type}

    def raise_for_status(self):
        pass

    def iter_bytes(self):
        yield self._body


class _FakeClient:
    """Stub httpx.Client: serves one canned response or raises."""

    body = b""
    content_type = "text/plain"
    error: Exception | None = None

    def __init__(self, *args, **kwargs):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def stream(self, method, url):
        if self.error is not None:
            raise self.error
        response = _FakeResponse(self.body, self.content_type)

        class _Ctx:
            def __enter__(self_inner):
                return response

            def __exit__(self_inner, *args):
                return False

        return _Ctx()


class TestLocalFileSniffing(unittest.TestCase):
    def test_srt_file_is_text(self):
        with tempfile.NamedTemporaryFile(suffix=".srt") as f:
            result = triage_local_file(Path(f.name))
        self.assertEqual(result.kind, "text")
        self.assertEqual(result.tags, ["input:text", "format:srt"])
        self.assertEqual(result.text_path, Path(f.name))

    def test_vtt_and_txt_formats(self):
        with tempfile.NamedTemporaryFile(suffix=".vtt") as f:
            self.assertEqual(triage_local_file(Path(f.name)).tags[1], "format:vtt")
        with tempfile.NamedTemporaryFile(suffix=".txt") as f:
            self.assertEqual(triage_local_file(Path(f.name)).tags[1], "format:prose")

    def test_audio_file_is_media(self):
        with tempfile.NamedTemporaryFile(suffix=".mp3") as f:
            result = triage_local_file(Path(f.name))
        self.assertEqual(result.kind, "media")
        self.assertEqual(result.tags, ["input:media", "source:file"])
        self.assertIsNone(result.text_path)

    def test_unknown_extension_without_signature_fails(self):
        with tempfile.NamedTemporaryFile(suffix=".xyz") as f:
            f.write(b"just some bytes")
            f.flush()
            with self.assertRaises(TriageError):
                triage_local_file(Path(f.name))

    def test_unknown_extension_with_mp3_signature_is_media(self):
        with tempfile.NamedTemporaryFile(suffix=".xyz") as f:
            f.write(b"ID3\x04\x00\x00\x00\x00\x00\x00")
            f.flush()
            result = triage_local_file(Path(f.name))
        self.assertEqual(result.kind, "media")


class TestUrlTriage(unittest.TestCase):
    def _run(self, tmp: Path, body: bytes, content_type: str, *, media: bool):
        fake = type("F", (_FakeClient,), {"body": body, "content_type": content_type})
        with mock.patch("voice_knowledge_lab.triage._probe_media_url", return_value=media), \
                mock.patch("voice_knowledge_lab.triage.httpx.Client", fake):
            return triage_url("https://example.com/x", tmp)

    def test_media_url_short_circuits_without_fetch(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = type("F", (_FakeClient,), {})
            with mock.patch("voice_knowledge_lab.triage._probe_media_url", return_value=True), \
                    mock.patch("voice_knowledge_lab.triage.httpx.Client", fake):
                result = triage_url("https://youtube.com/watch?v=x", Path(tmp))
            self.assertFalse((Path(tmp) / "00_input.txt").exists())
        self.assertEqual(result.kind, "media")
        self.assertEqual(result.tags, ["input:media", "source:url"])

    def test_html_url_is_text_html_and_body_is_persisted(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = self._run(Path(tmp), b"<html><body>hi</body></html>", "text/html", media=False)
            self.assertEqual(result.tags, ["input:text", "format:html"])
            self.assertEqual(result.text_path, Path(tmp) / "00_input.txt")
            self.assertEqual(result.text_path.read_text(), "<html><body>hi</body></html>")

    def test_srt_url_sniffed_by_cue_pattern(self):
        body = b"1\n00:00:01,000 --> 00:00:04,000\nHello\n"
        with tempfile.TemporaryDirectory() as tmp:
            result = self._run(Path(tmp), body, "application/octet-stream", media=False)
        self.assertEqual(result.tags[1], "format:srt")

    def test_vtt_url_sniffed_by_webvtt_header(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = self._run(Path(tmp), b"WEBVTT\n\n00:00.000 --> 00:01.000\nHi\n", "text/plain", media=False)
        self.assertEqual(result.tags[1], "format:vtt")

    def test_plain_url_is_prose(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = self._run(Path(tmp), b"Once upon a time...", "text/plain", media=False)
        self.assertEqual(result.tags[1], "format:prose")

    def test_fetch_failure_is_reported(self):
        fake = type("F", (_FakeClient,), {"error": httpx.HTTPError("boom")})
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch("voice_knowledge_lab.triage._probe_media_url", return_value=False), \
                    mock.patch("voice_knowledge_lab.triage.httpx.Client", fake):
                with self.assertRaises(TriageError):
                    triage_url("https://example.com/x", Path(tmp))


class TestTriageDispatch(unittest.TestCase):
    def test_url_without_run_dir_fails(self):
        with self.assertRaises(TriageError):
            triage("https://example.com/x")

    def test_local_path_dispatches_to_file_sniffing(self):
        with tempfile.NamedTemporaryFile(suffix=".srt") as f:
            self.assertEqual(triage(f.name).kind, "text")


if __name__ == "__main__":
    unittest.main()
