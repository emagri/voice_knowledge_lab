"""Classify batch input as text or media before any heavy processing runs.

Triage is the first stage of the batch pipeline (change
generalized-text-input). Local files are sniffed by extension, with a
magic-byte fallback for unknown extensions; anything unrecognizable fails
loudly rather than being guessed into a multi-hour STT run. URLs are probed
with yt-dlp metadata (no download) first — a recognized media site keeps the
existing resolve-to-MP3 path — and otherwise fetched with a bounded plain
HTTP GET whose content is sniffed into srt/vtt/html/prose text tiers.

The outcome carries tags (e.g. ``["input:text", "format:srt"]``) that the CLI
prints and the pipeline persists as ``triage.json`` in the run directory.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import httpx

TEXT_EXTENSIONS = {".txt", ".srt", ".vtt", ".md"}
EXTENSION_FORMATS = {".srt": "srt", ".vtt": "vtt", ".txt": "prose", ".md": "prose"}
MEDIA_EXTENSIONS = {
    # audio
    ".wav", ".mp3", ".m4a", ".m4b", ".flac", ".ogg", ".oga", ".opus",
    ".aac", ".wma", ".aiff", ".aif",
    # video containers
    ".mp4", ".mkv", ".webm", ".mov", ".avi", ".wmv", ".flv", ".m4v", ".ts",
}
# Bounded fetch for text URLs: enough to sniff and parse, not a video download.
MAX_TEXT_FETCH_BYTES = 4 * 1024 * 1024
FETCH_TIMEOUT_SECONDS = 30.0

_SRT_CUE_RE = re.compile(r"\d+\s*\r?\n\s*\d{2}:\d{2}:\d{2}[.,]\d{3}\s*-->")


class TriageError(RuntimeError):
    """The input could not be classified as text or media."""


@dataclass(frozen=True)
class TriageResult:
    """Outcome of triage: input kind, reportable tags, and text payload path.

    ``text_path`` is set for text inputs: the local file as given, or — for a
    text URL — the fetched body written by triage into the run directory so
    later stages never refetch. ``None`` for media inputs.
    """

    kind: str  # "text" | "media"
    tags: list[str] = field(default_factory=list)
    text_path: Path | None = None


def _format_for_extension(suffix: str) -> str:
    return EXTENSION_FORMATS.get(suffix, "prose")


def _looks_like_media(path: Path) -> bool:
    """Magic-byte check for unknown extensions (first 16 bytes)."""
    try:
        head = path.read_bytes()[:16]
    except OSError:
        return False
    if head.startswith(b"ID3"):
        return True
    if len(head) >= 2 and head[0] == 0xFF and (head[1] & 0xE0) == 0xE0:
        return True  # MPEG audio frame sync
    if head.startswith((b"RIFF", b"fLaC", b"OggS")):
        return True
    if len(head) >= 8 and head[4:8] == b"ftyp":
        return True  # mp4/m4a/mov
    if head.startswith(b"\x1a\x45\xdf\xa3"):
        return True  # matroska/webm
    return False


def triage_local_file(path: Path) -> TriageResult:
    """Classify a local file by extension, then magic bytes, else fail."""
    suffix = path.suffix.lower()
    if suffix in TEXT_EXTENSIONS:
        return TriageResult(
            kind="text",
            tags=["input:text", f"format:{_format_for_extension(suffix)}"],
            text_path=path,
        )
    if suffix in MEDIA_EXTENSIONS:
        return TriageResult(kind="media", tags=["input:media", "source:file"])
    if _looks_like_media(path):
        return TriageResult(kind="media", tags=["input:media", "source:file"])
    raise TriageError(
        f"cannot classify {path} as text or media: unknown extension "
        f"{suffix!r} and no recognized media signature"
    )


def _probe_media_url(url: str) -> bool:
    """True when yt-dlp recognizes the URL as remote media (no download)."""
    import yt_dlp

    opts = {"quiet": True, "no_warnings": True, "skip_download": True}
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            ydl.extract_info(url, download=False, process=False)
        return True
    except yt_dlp.utils.DownloadError:
        return False
    except yt_dlp.utils.ExtractorError:
        return False


def _sniff_text_format(body: str, content_type: str) -> str:
    if "vtt" in content_type or body.lstrip().startswith("WEBVTT"):
        return "vtt"
    if "x-subrip" in content_type or _SRT_CUE_RE.search(body):
        return "srt"
    if "html" in content_type or body.lstrip()[:1] == "<":
        return "html"
    return "prose"


def triage_url(url: str, run_dir: Path) -> TriageResult:
    """Probe a URL: media via yt-dlp metadata, else a bounded text fetch.

    The fetched body of a text URL is written to ``run_dir/00_input.txt`` so
    the text-ingestion tier reads one local file and never refetches.
    """
    if _probe_media_url(url):
        return TriageResult(kind="media", tags=["input:media", "source:url"])
    try:
        with httpx.Client(timeout=FETCH_TIMEOUT_SECONDS, follow_redirects=True) as client:
            with client.stream("GET", url) as response:
                response.raise_for_status()
                content_type = response.headers.get("content-type", "")
                chunks: list[bytes] = []
                total = 0
                for chunk in response.iter_bytes():
                    chunks.append(chunk)
                    total += len(chunk)
                    if total >= MAX_TEXT_FETCH_BYTES:
                        break
    except httpx.HTTPError as exc:
        raise TriageError(f"could not fetch {url} as text: {exc}") from exc
    body = b"".join(chunks).decode("utf-8", errors="replace")
    text_path = run_dir / "00_input.txt"
    text_path.write_text(body, encoding="utf-8")
    return TriageResult(
        kind="text",
        tags=["input:text", f"format:{_sniff_text_format(body, content_type)}"],
        text_path=text_path,
    )


def triage(source: str | Path, run_dir: Path | None = None) -> TriageResult:
    """Triage a batch input (local path or URL) before any heavy step runs."""
    text = str(source)
    if text.startswith(("http://", "https://")):
        if run_dir is None:
            raise TriageError("text URL triage requires a run directory for the fetched body")
        return triage_url(text, run_dir)
    return triage_local_file(Path(text))
