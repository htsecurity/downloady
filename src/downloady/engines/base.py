"""Engine contract.

An engine turns a URL into files on disk. Engines are synchronous and run in a
worker thread owned by the job manager. They must:

* call ``ctx.report(...)`` with progress (it is cheap and thread-safe; the job
  manager throttles it),
* call ``ctx.check_cancelled()`` often (or raise ``JobCancelledError`` from a
  yt-dlp progress hook) so a cancel takes effect within about a second,
* raise ``EngineError`` (with a stable ``ErrorCode``) for every expected failure,
* write files only below ``ctx.settings.download_dir`` (via ``downloady.organizer``),
* never accept raw yt-dlp options from clients: only ``Preset`` + ``JobOptions``.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from downloady.models import (
    EntryMeta,
    ErrorCode,
    InspectResult,
    JobOptions,
    JobPhase,
    NewLibraryItem,
    Preset,
    Settings,
)


class EngineError(Exception):
    """An expected failure with a stable code the UI can translate."""

    def __init__(self, code: ErrorCode, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class JobCancelledError(EngineError):
    def __init__(self) -> None:
        super().__init__(ErrorCode.CANCELED, "Canceled by the user")


@dataclass(frozen=True)
class ProgressUpdate:
    """A progress report. ``None`` fields mean "unchanged"."""

    phase: JobPhase | None = None
    progress: float | None = None  # 0..1 for the current job
    downloaded_bytes: int | None = None
    total_bytes: int | None = None
    speed: float | None = None  # bytes/s
    eta: int | None = None  # seconds
    title: str | None = None
    thumbnail: str | None = None
    matched_url: str | None = None


@dataclass(frozen=True)
class DownloadContext:
    job_id: str
    url: str
    preset: Preset
    options: JobOptions
    settings: Settings
    thumbs_dir: Path  # where to save small local thumbnails/covers (app data dir)
    report: Callable[[ProgressUpdate], None]
    cancel_event: threading.Event = field(default_factory=threading.Event)
    entry: EntryMeta | None = None  # pre-resolved metadata when the job is a collection child
    playlist_title: str | None = None  # parent collection title, for templates/m3u

    def check_cancelled(self) -> None:
        if self.cancel_event.is_set():
            raise JobCancelledError


class Engine(Protocol):
    """Implemented by YtDlpEngine, MusicEngine, GalleryEngine and DirectEngine."""

    name: str

    def inspect(self, url: str, settings: Settings) -> InspectResult:
        """Read metadata without downloading. For collections, list every entry
        (``extract_flat``-style, no per-entry network round trips beyond what the
        source needs). Raise ``EngineError`` on failure."""
        ...

    def download(self, ctx: DownloadContext) -> list[NewLibraryItem]:
        """Download ONE item (never a whole collection: the job manager expands
        collections into child jobs using ``inspect().entries``). Return one
        ``NewLibraryItem`` per file produced. Raise ``EngineError`` on failure."""
        ...
