"""EngineRouter: pick the engine for a URL (see docs/architecture.md).

Music services (Spotify/Deezer/Apple Music) -> MusicEngine. Everything else -> yt-dlp;
when yt-dlp does not support the URL or finds no video in it, gallery-dl (if it knows
the site), then a plain file download. Otherwise ``EngineError(UNSUPPORTED_URL)``.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Sequence
from typing import Protocol, runtime_checkable

from downloady.engines.base import Engine, EngineError
from downloady.models import ErrorCode, InspectResult, Settings
from downloady.sources import detect_platform, is_music_service

log = logging.getLogger("downloady.engines.router")

MUSIC, YTDLP, GALLERY, DIRECT = "music", "ytdlp", "gallery", "direct"

# yt-dlp messages meaning "this page has no video" (image posts, text tweets...).
_NO_VIDEO = re.compile(
    r"no video formats found|no (video|media|formats?)( could be)? found|"
    r"there is no video|no video could be found|does not contain (any )?video",
    re.IGNORECASE,
)


@runtime_checkable
class SupportsUrl(Protocol):
    """Engines that can tell cheaply whether they know a URL (GalleryEngine)."""

    def supports(self, url: str) -> bool: ...


def _default_engines() -> list[Engine]:
    # Imported lazily so tests can build a router from fakes without these modules.
    from downloady.engines.direct import DirectEngine
    from downloady.engines.gallery import GalleryEngine
    from downloady.engines.music import MusicEngine
    from downloady.engines.ytdlp import YtDlpEngine

    return [MusicEngine(), YtDlpEngine(), GalleryEngine(), DirectEngine()]


def should_fall_back(error: EngineError) -> bool:
    """yt-dlp failures that another engine may handle."""
    if error.code is ErrorCode.UNSUPPORTED_URL:
        return True
    return bool(_NO_VIDEO.search(error.message))


class EngineRouter:
    def __init__(self, engines: Sequence[Engine] | None = None) -> None:
        chosen = list(engines) if engines is not None else _default_engines()
        self._engines: dict[str, Engine] = {engine.name: engine for engine in chosen}

    def get(self, name: str) -> Engine:
        """The engine named in ``InspectResult.engine`` / ``Job.engine``."""
        try:
            return self._engines[name]
        except KeyError:
            raise EngineError(ErrorCode.UNSUPPORTED_URL, f"Unknown engine: {name}") from None

    def inspect(self, url: str, settings: Settings) -> InspectResult:
        platform, _name = detect_platform(url)
        if is_music_service(platform):
            return self.get(MUSIC).inspect(url, settings)
        try:
            return self.get(YTDLP).inspect(url, settings)
        except EngineError as error:
            if not should_fall_back(error):
                raise
            first_error = error
        log.info("yt-dlp cannot handle %s (%s); trying fallbacks", url, first_error.message)
        return self._fallback(url, settings, first_error)

    def _fallback(self, url: str, settings: Settings, first_error: EngineError) -> InspectResult:
        gallery = self._engines.get(GALLERY)
        if gallery is not None and isinstance(gallery, SupportsUrl) and gallery.supports(url):
            try:
                return gallery.inspect(url, settings)
            except EngineError as error:
                log.info("gallery-dl cannot handle %s: %s", url, error.message)
        direct = self._engines.get(DIRECT)
        if direct is not None:
            try:
                return direct.inspect(url, settings)
            except EngineError as error:
                log.info("Not a downloadable file %s: %s", url, error.message)
        raise EngineError(
            ErrorCode.UNSUPPORTED_URL, f"No engine can download this URL ({first_error.message})"
        )
