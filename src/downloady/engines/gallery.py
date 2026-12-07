"""GalleryEngine: image posts and galleries through gallery-dl (run as a subprocess).

A subprocess keeps gallery-dl's global config out of the server process and makes a
cancel a plain ``terminate()``. One job downloads the whole gallery.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from downloady.engines.base import DownloadContext, EngineError, JobCancelledError, ProgressUpdate
from downloady.engines.ytdlp_common import classify_message
from downloady.models import (
    ErrorCode,
    InspectResult,
    JobPhase,
    MediaKind,
    NewLibraryItem,
    Platform,
    Preset,
    Settings,
)
from downloady.organizer import build_target, prune_empty_dirs, sanitize_component
from downloady.sources import detect_platform

log = logging.getLogger("downloady.engines.gallery")

INSPECT_TIMEOUT = 90.0
DOWNLOAD_TIMEOUT = 3 * 3600.0
INSPECT_LIMIT = 200  # files listed at inspect time; more means "unknown count"
POLL_INTERVAL = 0.2
KILL_GRACE = 3.0
SKIP_PREFIX = "# "
PARTS_DIR = ".downloady-parts"  # per-job gallery-dl .part folders, inside the library
_MSG_DIRECTORY = 2
_MSG_URL = 3
_MSG_QUEUE = 6
_MSG_ERROR = -1
VIDEO_EXTS = frozenset(
    {"mp4", "webm", "mkv", "mov", "m4v", "avi", "flv", "3gp", "mpg", "mpeg", "ogv", "ts", "wmv"}
)
_ERROR_CLASSES = {
    "NoExtractorError": ErrorCode.UNSUPPORTED_URL,
    "NotFoundError": ErrorCode.UNAVAILABLE,
    "AuthenticationError": ErrorCode.LOGIN_REQUIRED,
    "AuthorizationError": ErrorCode.LOGIN_REQUIRED,
    "AuthRequired": ErrorCode.LOGIN_REQUIRED,
    "TimeoutError": ErrorCode.NETWORK,
}
_TITLE_KEYS = ("title", "gallery_title", "album_title", "description", "content", "caption")
_PERSON_KEYS = ("username", "uploader", "artist", "author", "user", "owner", "channel")
_ID_KEYS = ("gallery_id", "post_id", "id")
_TITLE_MAX = 120


@dataclass(frozen=True)
class RunResult:
    returncode: int
    stdout: list[str]
    stderr: list[str]


Runner = Callable[
    [Sequence[str], float, threading.Event | None, Callable[[str], None] | None], RunResult
]
"""``runner(argv, timeout, cancel_event, on_stdout_line) -> RunResult``."""


@dataclass(frozen=True)
class GalleryMeta:
    title: str | None = None
    uploader: str | None = None
    media_id: str | None = None
    thumbnail: str | None = None
    category: str | None = None
    count: int | None = None


def _gallery_dl_supports(url: str) -> bool:
    from gallery_dl import extractor  # heavy import: only when routing needs it

    try:
        found = extractor.find(url)
    except Exception as exc:  # a broken extractor pattern must not break routing
        log.info("gallery-dl could not check %s: %s", url, exc)
        return False
    # "directlink" matches any URL ending in a file extension: plain files go to the
    # direct engine, which sorts them into Videos/Music/Images/Files by content type.
    return found is not None and getattr(found, "category", "") != "directlink"


class GalleryEngine:
    name = "gallery"

    def __init__(
        self, runner: Runner | None = None, finder: Callable[[str], bool] | None = None
    ) -> None:
        self._run: Runner = runner or run_process
        self._supports = finder or _gallery_dl_supports

    def supports(self, url: str) -> bool:
        return self._supports(url)

    # ------------------------------------------------------------------ inspect

    def inspect(self, url: str, settings: Settings) -> InspectResult:
        meta = self._metadata(url, settings, limit=INSPECT_LIMIT, timeout=INSPECT_TIMEOUT)
        platform, platform_name = _platform(url, meta)
        return InspectResult(
            url=url,
            platform=platform,
            platform_name=platform_name,
            engine=self.name,
            kind=MediaKind.IMAGE,
            media_id=meta.media_id,
            title=meta.title,
            uploader=meta.uploader,
            thumbnail=meta.thumbnail,
            entry_count=meta.count,
            suggested_preset=Preset.AUTO,
        )

    def _metadata(
        self,
        url: str,
        settings: Settings,
        *,
        limit: int,
        timeout: float,
        cancel_event: threading.Event | None = None,
    ) -> GalleryMeta:
        argv = [*base_command(settings), "--range", f"1-{limit}", "-j", url]
        result = self._run(argv, timeout, cancel_event, None)
        messages = _parse_messages(result)
        return gallery_meta(messages, limit=limit)

    # ------------------------------------------------------------------ download

    def download(self, ctx: DownloadContext) -> list[NewLibraryItem]:
        ctx.check_cancelled()
        ctx.report(ProgressUpdate(phase=JobPhase.RESOLVING))
        meta = self._metadata(
            ctx.url, ctx.settings, limit=1, timeout=INSPECT_TIMEOUT, cancel_event=ctx.cancel_event
        )
        platform, _name = _platform(ctx.url, meta)
        folder = build_target(
            ctx.settings,
            MediaKind.IMAGE,
            {"platform": platform, "uploader": meta.uploader, "title": meta.title},
        )
        folder.mkdir(parents=True, exist_ok=True)
        parts = part_dir(ctx.settings, ctx.job_id)
        parts.mkdir(parents=True, exist_ok=True)
        ctx.report(ProgressUpdate(phase=JobPhase.DOWNLOADING, title=meta.title))
        progress = _FileProgress(ctx, meta.count)
        argv = [
            *base_command(ctx.settings),
            *("-o", f"part-directory={parts}"),
            *("-D", str(folder), ctx.url),
        ]
        try:
            result = self._run(argv, DOWNLOAD_TIMEOUT, ctx.cancel_event, progress.on_line)
        except JobCancelledError:
            _remove_own_files(folder, progress.reported)
            raise
        finally:
            _remove_part_dir(parts, ctx.settings)
        files = downloaded_files(result.stdout, folder)
        if not files:
            raise _failure(result, "gallery-dl found no files to download")
        if result.returncode != 0:
            log.warning("gallery-dl exited with %s after %d files", result.returncode, len(files))
        ctx.report(ProgressUpdate(phase=JobPhase.DONE, progress=1.0))
        return [_item(path, i, len(files), meta, platform, ctx.url) for i, path in enumerate(files)]


# --------------------------------------------------------------------------- process


def base_command(settings: Settings) -> list[str]:
    argv = [
        sys.executable,
        "-m",
        "gallery_dl",
        "--config-ignore",
        "--no-input",
        "-o",
        "output.mode=pipe",
        "-o",
        "output.ansi=false",
    ]
    if settings.cookies_file:
        # Read-only: never let gallery-dl rewrite the user's cookies.txt.
        argv += ["--cookies", str(Path(settings.cookies_file).expanduser())]
        argv += ["-o", "cookies-update=false"]
    elif settings.cookies_from_browser != "none":
        argv += ["--cookies-from-browser", settings.cookies_from_browser]
    return argv


def run_process(
    argv: Sequence[str],
    timeout: float,
    cancel_event: threading.Event | None,
    on_line: Callable[[str], None] | None,
) -> RunResult:
    """Run ``argv`` (no shell), stream stdout lines, honour cancel and timeout."""
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
    process = subprocess.Popen(  # noqa: S603 - fixed argv, never a shell
        list(argv),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )
    stdout: list[str] = []
    stderr: list[str] = []
    readers = [
        threading.Thread(target=_pump, args=(process.stdout, stdout, on_line), daemon=True),
        threading.Thread(target=_pump, args=(process.stderr, stderr, None), daemon=True),
    ]
    for reader in readers:
        reader.start()
    _wait(process, timeout, cancel_event)
    for reader in readers:
        reader.join(timeout=KILL_GRACE)
    return RunResult(returncode=process.returncode or 0, stdout=stdout, stderr=stderr)


def _pump(stream: Any, sink: list[str], on_line: Callable[[str], None] | None) -> None:
    for raw in stream:
        line = raw.rstrip("\r\n")
        sink.append(line)
        if on_line is not None:
            try:
                on_line(line)
            except Exception:  # progress reporting must never stop the reader
                log.exception("progress callback failed")


def _wait(
    process: subprocess.Popen[str], timeout: float, cancel_event: threading.Event | None
) -> None:
    deadline = time.monotonic() + timeout
    while True:
        try:
            process.wait(timeout=POLL_INTERVAL)
            return
        except subprocess.TimeoutExpired:
            pass
        if cancel_event is not None and cancel_event.is_set():
            _stop(process)
            raise JobCancelledError
        if time.monotonic() > deadline:
            _stop(process)
            raise EngineError(ErrorCode.NETWORK, "gallery-dl timed out")


def _stop(process: subprocess.Popen[str]) -> None:
    process.terminate()
    try:
        process.wait(timeout=KILL_GRACE)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=KILL_GRACE)


# --------------------------------------------------------------------------- parsing


def _parse_messages(result: RunResult) -> list[list[Any]]:
    text = "\n".join(result.stdout).strip()
    try:
        data = json.loads(text) if text else []
    except json.JSONDecodeError as exc:
        raise _failure(result, "gallery-dl returned unreadable metadata") from exc
    messages = [m for m in data if isinstance(m, list) and m] if isinstance(data, list) else []
    errors = [m for m in messages if m[0] == _MSG_ERROR and len(m) > 1]
    has_files = any(m[0] in {_MSG_URL, _MSG_QUEUE} for m in messages)
    if errors and not has_files:
        raise error_from_message(errors[0][1])
    if not has_files:
        raise _failure(result, "gallery-dl found no files at this URL")
    return messages


def error_from_message(payload: object) -> EngineError:
    info = payload if isinstance(payload, Mapping) else {}
    name = str(info.get("error") or "")
    message = str(info.get("message") or name or "gallery-dl failed")
    code = _ERROR_CLASSES.get(name)
    if code is None:
        code = classify_message(message)
    return EngineError(code, message[:500])


def _failure(result: RunResult, fallback: str) -> EngineError:
    """Best error from gallery-dl's stderr (``[category][error] ...`` lines)."""
    errors = [line for line in result.stderr if "[error]" in line or "error:" in line.lower()]
    message = (errors[-1] if errors else fallback).strip()
    code = classify_message(message)
    if code is ErrorCode.UNKNOWN and not errors:
        code = ErrorCode.UNAVAILABLE
    return EngineError(code, message[:500])


def gallery_meta(messages: Sequence[Sequence[Any]], *, limit: int) -> GalleryMeta:
    kwdicts = [m[-1] for m in messages if m[0] in {_MSG_DIRECTORY, _MSG_URL, _MSG_QUEUE}]
    first: Mapping[str, Any] = next((k for k in kwdicts if isinstance(k, Mapping)), {})
    urls = [m for m in messages if m[0] in {_MSG_URL, _MSG_QUEUE}]
    file_urls = [str(m[1]) for m in messages if m[0] == _MSG_URL and len(m) > 2]
    declared = first.get("count")
    if isinstance(declared, int) and declared > 0:
        count: int | None = declared
    else:
        count = len(urls) if len(urls) < limit else None
    return GalleryMeta(
        title=_title(first),
        uploader=_person(first),
        media_id=_first_str(first, _ID_KEYS),
        thumbnail=next((u for u in file_urls if u.startswith(("http://", "https://"))), None),
        category=_first_str(first, ("category",)),
        count=count,
    )


def _title(kwdict: Mapping[str, Any]) -> str | None:
    text = _first_str(kwdict, _TITLE_KEYS)
    if not text:
        return None
    line = text.strip().splitlines()[0].strip()
    return line[:_TITLE_MAX] or None


def _person(kwdict: Mapping[str, Any]) -> str | None:
    for key in _PERSON_KEYS:
        value = kwdict.get(key)
        if isinstance(value, Mapping):
            value = value.get("name") or value.get("username") or value.get("nick")
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _first_str(kwdict: Mapping[str, Any], keys: Sequence[str]) -> str | None:
    for key in keys:
        value = kwdict.get(key)
        if isinstance(value, bool) or value is None:
            continue
        if isinstance(value, str | int | float):
            text = str(value).strip()
            if text:
                return text
    return None


def _platform(url: str, meta: GalleryMeta) -> tuple[Platform, str]:
    platform, name = detect_platform(url)
    if platform == "generic" and meta.category and meta.category != "directlink":
        return meta.category.lower(), name
    return platform, name


# --------------------------------------------------------------------------- results


class _FileProgress:
    """Progress by file count (gallery-dl prints one path per finished file)."""

    def __init__(self, ctx: DownloadContext, total: int | None) -> None:
        self._ctx = ctx
        self._total = total
        self._done = 0
        self.reported: list[str] = []

    def on_line(self, line: str) -> None:
        if not line.strip():
            return
        self.reported.append(line.strip())
        self._done += 1
        if self._total:
            fraction = min(self._done / self._total, 0.999)
        else:
            fraction = self._done / (self._done + 1)  # unknown total: keep moving
        self._ctx.report(ProgressUpdate(phase=JobPhase.DOWNLOADING, progress=fraction))


def downloaded_files(lines: Sequence[str], folder: Path) -> list[Path]:
    """Paths gallery-dl reported, inside ``folder`` only. Skipped files (already on
    disk) are returned only when nothing new was downloaded."""
    root = folder.resolve()
    new: list[Path] = []
    skipped: list[Path] = []
    for line in lines:
        text = line.strip()
        if not text:
            continue
        bucket = skipped if text.startswith(SKIP_PREFIX) else new
        path = Path(text.removeprefix(SKIP_PREFIX)).resolve()
        if path.is_file() and path.is_relative_to(root) and path not in bucket:
            bucket.append(path)
    return new or skipped


def part_dir(settings: Settings, job_id: str) -> Path:
    """``<library>/.downloady-parts/<job>``: gallery-dl writes this job's ``.part`` files
    there (same disk, so finishing a file is a rename), never next to other jobs'."""
    root = Path(settings.download_dir).expanduser().resolve()
    return root / PARTS_DIR / sanitize_component(job_id)


def _remove_part_dir(parts: Path, settings: Settings) -> None:
    """Partials are private to the job, so the whole folder goes when it ends."""
    shutil.rmtree(parts, ignore_errors=True)
    prune_empty_dirs(parts.parent, Path(settings.download_dir).expanduser().resolve())


def _remove_own_files(folder: Path, reported: Sequence[str]) -> None:
    """On cancel: delete the files this run reported. Other jobs may be writing into the
    same folder (same uploader), so nothing else is touched; partials live in the job's
    own part folder."""
    root = folder.resolve()
    own = {Path(line).resolve() for line in reported if not line.startswith(SKIP_PREFIX)}
    for path in own:
        if not path.is_relative_to(root) or not path.is_file():
            continue
        try:
            path.unlink()
        except OSError as exc:
            log.warning("Could not remove %s: %s", path, exc)


def _item(
    path: Path, index: int, total: int, meta: GalleryMeta, platform: Platform, source_url: str
) -> NewLibraryItem:
    ext = path.suffix.lower().lstrip(".")
    base_title = meta.title or path.stem
    title = f"{base_title} ({index + 1}/{total})" if total > 1 else base_title
    return NewLibraryItem(
        kind=MediaKind.VIDEO if ext in VIDEO_EXTS else MediaKind.IMAGE,
        file_path=str(path),
        title=title,
        platform=platform,
        source_url=source_url,
        media_id=f"{meta.media_id}:{index + 1}" if meta.media_id and total > 1 else meta.media_id,
        uploader=meta.uploader,
    )
