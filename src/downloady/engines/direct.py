"""DirectEngine: plain file links (a .zip, .pdf or .mp4 served as a file, not a page)."""

from __future__ import annotations

import logging
import mimetypes
import re
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from email.message import Message
from pathlib import Path, PurePosixPath
from urllib.parse import unquote, urlsplit

import httpx

from downloady.engines.base import DownloadContext, EngineError, JobCancelledError, ProgressUpdate
from downloady.models import (
    ErrorCode,
    InspectResult,
    JobPhase,
    MediaKind,
    NewLibraryItem,
    Preset,
    Settings,
)
from downloady.organizer import build_target, sanitize_component, unique_path
from downloady.sources import detect_platform

log = logging.getLogger("downloady.engines.direct")

PLATFORM = "direct"
TIMEOUT = 15.0
CHUNK_SIZE = 256 * 1024
REPORT_INTERVAL = 0.25  # seconds between progress reports
HTML_TYPES = frozenset({"text/html", "application/xhtml+xml"})
GENERIC_TYPES = frozenset({"", "application/octet-stream", "binary/octet-stream"})
FALLBACK_NAME = "download"
_HTTP_ERRORS = {
    401: ErrorCode.LOGIN_REQUIRED,
    403: ErrorCode.LOGIN_REQUIRED,
    404: ErrorCode.UNAVAILABLE,
    410: ErrorCode.UNAVAILABLE,
    429: ErrorCode.RATE_LIMITED,
}
_RFC5987 = re.compile(r"^(?P<charset>[\w!#$%&+^`{}~-]*)'[\w-]*'(?P<value>.*)$")


@dataclass(frozen=True)
class RemoteFile:
    """What a HEAD/GET says about a link."""

    url: str  # after redirects
    name: str  # sanitised file name with extension
    size: int | None
    mime: str
    kind: MediaKind


class DirectEngine:
    """Downloads a single file over HTTP(S), streaming to ``<name>.part`` first."""

    name = "direct"

    def __init__(self, timeout: float = TIMEOUT) -> None:
        self._timeout = timeout

    # ------------------------------------------------------------------ inspect

    def probe(self, url: str) -> RemoteFile:
        """HEAD (fallback: streamed GET, body not read). Raises when it is a web page."""
        with self._client() as client, _http_errors():
            response = client.head(url)
            if response.status_code >= 400 or not response.headers.get("content-type"):
                with client.stream("GET", url) as streamed:
                    return remote_file(streamed)
            return remote_file(response)

    def inspect(self, url: str, settings: Settings) -> InspectResult:  # noqa: ARG002
        remote = self.probe(url)
        _platform, host = detect_platform(url)
        return InspectResult(
            url=url,
            platform=PLATFORM,
            platform_name=host,
            engine=self.name,
            kind=remote.kind,
            title=remote.name,
            uploader=host,
            suggested_preset=Preset.AUTO,  # presets do not apply to plain files
        )

    # ------------------------------------------------------------------ download

    def download(self, ctx: DownloadContext) -> list[NewLibraryItem]:
        ctx.check_cancelled()
        with self._client() as client, _http_errors(), client.stream("GET", ctx.url) as response:
            remote = remote_file(response)
            ctx.report(ProgressUpdate(phase=JobPhase.DOWNLOADING, title=remote.name))
            final = unique_path(target_folder(ctx.settings, remote, ctx.url) / remote.name)
            part = final.with_name(final.name + ".part")
            try:
                _stream_to(response, part, remote.size, ctx)
            except BaseException:
                part.unlink(missing_ok=True)
                raise
        path = unique_path(final)
        part.replace(path)
        ctx.report(ProgressUpdate(phase=JobPhase.DONE, progress=1.0))
        return [
            NewLibraryItem(
                kind=remote.kind,
                file_path=str(path),
                title=Path(remote.name).stem or remote.name,
                platform=PLATFORM,
                source_url=ctx.url,
                uploader=urlsplit(remote.url).hostname,
            )
        ]

    def _client(self) -> httpx.Client:
        return httpx.Client(timeout=self._timeout, follow_redirects=True)


# --------------------------------------------------------------------------- helpers


@contextmanager
def _http_errors() -> Iterator[None]:
    """httpx failures -> EngineError."""
    try:
        yield
    except (httpx.InvalidURL, httpx.UnsupportedProtocol) as exc:
        raise EngineError(ErrorCode.INVALID_URL, str(exc) or "Invalid URL") from exc
    except httpx.TimeoutException as exc:
        raise EngineError(ErrorCode.NETWORK, "The server timed out") from exc
    except httpx.HTTPError as exc:
        raise EngineError(ErrorCode.NETWORK, str(exc) or type(exc).__name__) from exc


def remote_file(response: httpx.Response) -> RemoteFile:
    status = response.status_code
    if status >= 400:
        code = _HTTP_ERRORS.get(status, ErrorCode.NETWORK)
        raise EngineError(code, f"HTTP error {status}")
    mime = response.headers.get("content-type", "").split(";")[0].strip().lower()
    if mime in HTML_TYPES:
        raise EngineError(ErrorCode.UNSUPPORTED_URL, "This link is a web page, not a file")
    url = str(response.url)
    name = file_name(response.headers.get("content-disposition"), url, mime)
    return RemoteFile(
        url=url,
        name=name,
        size=_content_length(response),
        mime=mime,
        kind=kind_for(mime, name),
    )


def _content_length(response: httpx.Response) -> int | None:
    if response.headers.get("content-encoding", "identity") not in {"", "identity"}:
        return None  # length of the compressed body, not of the file
    raw = response.headers.get("content-length", "")
    return int(raw) if raw.isdigit() else None


def file_name(disposition: str | None, url: str, mime: str) -> str:
    """Name from Content-Disposition, else the URL path; sanitised, with an extension."""
    raw = _disposition_name(disposition) or unquote(PurePosixPath(urlsplit(url).path).name)
    name = sanitize_component(raw) if raw.strip() else FALLBACK_NAME
    if name == "_":
        name = FALLBACK_NAME
    if not Path(name).suffix and mime not in GENERIC_TYPES:
        extension = mimetypes.guess_extension(mime) or ""
        name = sanitize_component(name + extension)
    return name


def _disposition_name(disposition: str | None) -> str | None:
    if not disposition:
        return None
    message = Message()
    message["content-disposition"] = disposition
    extended = message.get_param("filename*", header="content-disposition")
    if isinstance(extended, str):
        match = _RFC5987.match(extended)
        if match:
            charset = match.group("charset") or "utf-8"
            try:
                return unquote(match.group("value"), encoding=charset, errors="replace")
            except LookupError:
                return unquote(match.group("value"))
    elif isinstance(extended, tuple):  # (charset, language, value) already split
        return unquote(str(extended[2]))
    plain = message.get_filename()
    return plain if plain else None


def kind_for(mime: str, name: str) -> MediaKind:
    if mime in GENERIC_TYPES:
        mime = (mimetypes.guess_type(name)[0] or "").lower()
    if mime.startswith("video/"):
        return MediaKind.VIDEO
    if mime.startswith("audio/"):
        return MediaKind.AUDIO
    if mime.startswith("image/"):
        return MediaKind.IMAGE
    return MediaKind.FILE


def target_folder(settings: Settings, remote: RemoteFile, source_url: str) -> Path:
    """Library folder for a direct file. Folder templates (image/file) are used as is;
    file templates (video/audio) contribute their folder, the file keeps its own name."""
    host = urlsplit(remote.url).hostname or urlsplit(source_url).hostname or "web"
    fields = {"platform": PLATFORM, "uploader": host, "title": Path(remote.name).stem}
    target = build_target(settings, remote.kind, fields)
    if remote.kind in {MediaKind.VIDEO, MediaKind.AUDIO, MediaKind.MUSIC}:
        return target.parent
    return target


def _stream_to(
    response: httpx.Response, part: Path, total: int | None, ctx: DownloadContext
) -> None:
    part.parent.mkdir(parents=True, exist_ok=True)
    started = last_report = time.monotonic()
    done = 0
    with part.open("wb") as handle:
        for chunk in response.iter_bytes(CHUNK_SIZE):
            if ctx.cancel_event.is_set():
                raise JobCancelledError
            handle.write(chunk)
            done += len(chunk)
            now = time.monotonic()
            if now - last_report >= REPORT_INTERVAL:
                last_report = now
                ctx.report(_progress(done, total, now - started))
    if total is not None and done != total:
        raise EngineError(ErrorCode.NETWORK, f"Incomplete download ({done} of {total} bytes)")


def _progress(done: int, total: int | None, elapsed: float) -> ProgressUpdate:
    speed = done / elapsed if elapsed > 0 else None
    eta = int((total - done) / speed) if total and speed else None
    fraction = min(done / total, 0.999) if total else None
    return ProgressUpdate(
        phase=JobPhase.DOWNLOADING,
        progress=fraction,
        downloaded_bytes=done,
        total_bytes=total,
        speed=speed,
        eta=eta,
    )
