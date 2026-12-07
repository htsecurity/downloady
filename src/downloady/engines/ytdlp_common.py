"""Helpers shared by every engine that drives yt-dlp (YtDlpEngine and MusicEngine)."""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import yt_dlp

from downloady.engines.base import DownloadContext, EngineError, JobCancelledError, ProgressUpdate
from downloady.models import ErrorCode, JobPhase, Settings

log = logging.getLogger("downloady.ytdlp")

# Ordered: the first pattern that matches wins.
_ERROR_PATTERNS: tuple[tuple[re.Pattern[str], ErrorCode], ...] = tuple(
    (re.compile(pattern, re.IGNORECASE), code)
    for pattern, code in (
        (r"not a bot|confirm you.?re not a robot", ErrorCode.BOT_CHECK),
        (r"\bdrm\b|drm.?protected", ErrorCode.DRM),
        (
            r"ffmpeg (is )?not (found|installed)|ffprobe and ffmpeg not found",
            ErrorCode.FFMPEG_MISSING,
        ),
        (r"unsupported url|no suitable (extractor|info extractor)", ErrorCode.UNSUPPORTED_URL),
        (r"available in your country|geo.?restrict|geo.?block", ErrorCode.GEO_BLOCKED),
        (
            r"sign in to confirm your age|age.?restricted|private video|members.?only|"
            r"login required|requires? (authentication|login|account)|use --cookies",
            ErrorCode.LOGIN_REQUIRED,
        ),
        (r"http error 429|too many requests|rate.?limit", ErrorCode.RATE_LIMITED),
        (
            r"video unavailable|has been removed|no longer available|copyright|"
            r"this video is not available|does not exist|http error 404|http error 410",
            ErrorCode.UNAVAILABLE,
        ),
        (r"is live|live event|premieres in|this live", ErrorCode.LIVE_NOT_SUPPORTED),
        (
            r"no space left|disk full|errno 28|permission denied|read-only file system",
            ErrorCode.DISK,
        ),
        (
            r"timed? ?out|connection (reset|refused|aborted)|name or service not known|"
            r"nodename nor servname|temporary failure in name resolution|network is unreachable|"
            r"unable to download (webpage|json)|ssl",
            ErrorCode.NETWORK,
        ),
    )
)


def classify_message(message: str) -> ErrorCode:
    """Map a yt-dlp/gallery-dl error message to a stable ErrorCode."""
    for pattern, code in _ERROR_PATTERNS:
        if pattern.search(message):
            return code
    return ErrorCode.UNKNOWN


def _clean(message: str) -> str:
    text = re.sub(r"\x1b\[[0-9;]*m", "", message)  # ANSI colours
    text = re.sub(r"^ERROR:\s*", "", text.strip())
    return text[:500]


def map_error(exc: BaseException) -> EngineError:
    """Turn any exception raised by yt-dlp into an EngineError (cancellation preserved)."""
    if isinstance(exc, EngineError):
        return exc
    cause = getattr(exc, "exc_info", None)
    if cause and isinstance(cause, tuple) and isinstance(cause[1], EngineError):
        return cause[1]
    message = _clean(str(exc)) or type(exc).__name__
    return EngineError(classify_message(message), message)


class YtDlpLogger:
    """Routes yt-dlp output to ``logging`` (never to stdout: the server owns the terminal)."""

    def debug(self, msg: str) -> None:
        if msg.startswith("[debug] "):
            log.debug(msg)
        else:
            log.debug(msg)

    def info(self, msg: str) -> None:
        log.debug(msg)

    def warning(self, msg: str) -> None:
        log.info(_clean(msg))

    def error(self, msg: str) -> None:
        log.warning(_clean(msg))


def base_params(settings: Settings) -> dict[str, Any]:
    """Options every yt-dlp call uses. Engines add format/outtmpl/postprocessors on top."""
    params: dict[str, Any] = {
        "quiet": True,
        "noprogress": True,
        "no_warnings": False,
        "logger": YtDlpLogger(),
        "noplaylist": True,
        "retries": 10,
        "fragment_retries": 10,
        "extractor_retries": 3,
        "concurrent_fragment_downloads": 4,
        "socket_timeout": 30,
        "overwrites": False,
        "continuedl": True,
        "color": {"stdout": "no_color", "stderr": "no_color"},
    }
    params.update(cookie_params(settings))
    return params


def cookie_params(settings: Settings) -> dict[str, Any]:
    """yt-dlp cookie options: a cookies.txt file wins over browser cookies."""
    if settings.cookies_file:
        return {"cookiefile": str(Path(settings.cookies_file).expanduser())}
    if settings.cookies_from_browser != "none":
        return {"cookiesfrombrowser": (settings.cookies_from_browser, None, None, None)}
    return {}


class ReadOnlyCookiesYoutubeDL(yt_dlp.YoutubeDL):  # type: ignore[misc]
    """YoutubeDL that never writes the user's cookies.txt back.

    yt-dlp rewrites ``cookiefile`` on exit (non-atomically); with several downloads in
    parallel that could corrupt the user's file, so Downloady treats it as read-only.
    """

    def save_cookies(self) -> None:
        return None


def _as_int(value: object) -> int | None:
    if isinstance(value, int | float) and value >= 0:
        return int(value)
    return None


def make_progress_hook(ctx: DownloadContext, parts: int = 1) -> Callable[[dict[str, Any]], None]:
    """yt-dlp ``progress_hooks`` entry: reports progress and raises on cancel.

    ``parts`` is how many files yt-dlp downloads for this item (2 for video+audio).
    Overall progress = (finished parts + current fraction) / parts.
    """
    done = [0]
    last_file = [""]
    total_parts = max(parts, 1)

    def hook(status: dict[str, Any]) -> None:
        ctx.check_cancelled()
        filename = str(status.get("filename") or "")
        if status.get("status") == "finished":
            if filename != last_file[0]:
                done[0] = min(done[0] + 1, total_parts)
                last_file[0] = filename
            ctx.report(ProgressUpdate(progress=min(done[0] / total_parts, 1.0)))
            return
        if status.get("status") != "downloading":
            return
        downloaded = _as_int(status.get("downloaded_bytes"))
        total = _as_int(status.get("total_bytes")) or _as_int(status.get("total_bytes_estimate"))
        fraction = (downloaded / total) if downloaded is not None and total else 0.0
        overall = (done[0] + min(fraction, 1.0)) / total_parts
        ctx.report(
            ProgressUpdate(
                phase=JobPhase.DOWNLOADING,
                progress=min(overall, 0.999),
                downloaded_bytes=downloaded,
                total_bytes=total,
                speed=float(status["speed"])
                if isinstance(status.get("speed"), int | float)
                else None,
                eta=_as_int(status.get("eta")),
            )
        )

    return hook


def make_postprocessor_hook(ctx: DownloadContext) -> Callable[[dict[str, Any]], None]:
    """yt-dlp ``postprocessor_hooks`` entry: switches the phase to PROCESSING."""

    def hook(status: dict[str, Any]) -> None:
        ctx.check_cancelled()
        if status.get("status") == "started":
            ctx.report(ProgressUpdate(phase=JobPhase.PROCESSING))

    return hook


def ensure_not_cancelled(ctx: DownloadContext) -> None:
    """Alias kept for readability at call sites."""
    if ctx.cancel_event.is_set():
        raise JobCancelledError
