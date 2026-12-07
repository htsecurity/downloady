"""Environment report for ``GET /api/system`` and ``downloady doctor``.

Everything here is blocking (subprocesses, one HTTP call): callers run it in a thread.
"""

from __future__ import annotations

import logging
import os
import platform
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import httpx

from downloady import __version__
from downloady.models import Settings, SystemInfo, ToolStatus
from downloady.settings_store import SettingsError, ensure_writable_dir

log = logging.getLogger(__name__)

PYPI_URL = "https://pypi.org/pypi/yt-dlp/json"
PYPI_TIMEOUT = 3.0
LATEST_TTL = 6 * 3600.0
VERSION_TIMEOUT = 2.0

_latest_lock = threading.Lock()
_latest_cache: tuple[float, str | None] | None = None


def _first_line(binary: str, flag: str) -> str | None:
    try:
        proc = subprocess.run(  # noqa: S603 (fixed argv, no shell)
            [binary, flag],
            capture_output=True,
            text=True,
            timeout=VERSION_TIMEOUT,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        log.debug("%s %s failed: %s", binary, flag, exc)
        return None
    lines = (proc.stdout or proc.stderr or "").strip().splitlines()
    return lines[0].strip() if lines else None


def _binary_status(name: str, *, flag: str = "-version", note: str | None = None) -> ToolStatus:
    path = shutil.which(name)
    if path is None:
        return ToolStatus(name=name, found=False, note=note)
    return ToolStatus(name=name, found=True, path=path, version=_first_line(path, flag))


def ffmpeg_status(name: str = "ffmpeg") -> ToolStatus:
    note = "Needed to merge video+audio and convert. Install it from https://ffmpeg.org"
    status = _binary_status(name, note=note)
    if status.found and status.version:
        # "ffmpeg version 8.1 Copyright ..." -> "8.1"
        words = status.version.split()
        version = words[2] if len(words) > 2 and words[1] == "version" else status.version
        return status.model_copy(update={"version": version})
    return status


def js_runtime_status() -> ToolStatus:
    """Deno from the ``deno`` PyPI package (installed with yt-dlp[deno]) or PATH."""
    path: str | None = None
    try:
        import deno

        path = str(deno.find_deno_bin())
    except Exception as exc:  # the package raises various errors when the binary is absent
        log.debug("deno package not usable: %s", exc)
    path = path if path and Path(path).exists() else shutil.which("deno")
    if path is None:
        note = "YouTube needs a JS runtime for full quality: reinstall with yt-dlp[deno]"
        return ToolStatus(name="deno", found=False, note=note)
    line = _first_line(path, "--version")
    version = line.split()[1] if line and len(line.split()) > 1 else line
    return ToolStatus(name="deno", found=True, path=path, version=version)


def yt_dlp_status() -> ToolStatus:
    try:
        from yt_dlp.version import __version__ as version
    except ImportError:
        return ToolStatus(name="yt-dlp", found=False)
    return ToolStatus(name="yt-dlp", found=True, version=str(version))


def gallery_dl_status() -> ToolStatus:
    try:
        from gallery_dl.version import __version__ as version
    except ImportError:
        return ToolStatus(name="gallery-dl", found=False)
    return ToolStatus(name="gallery-dl", found=True, version=str(version))


def can_reveal() -> bool:
    if os.environ.get("DOWNLOADY_NO_REVEAL", "").strip() == "1":
        return False
    if sys.platform.startswith("linux"):
        return bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))
    return True


def fetch_latest_yt_dlp() -> str | None:
    """Latest yt-dlp on PyPI (3 s timeout). Network errors -> None."""
    try:
        response = httpx.get(PYPI_URL, timeout=PYPI_TIMEOUT, follow_redirects=True)
        response.raise_for_status()
        version = response.json()["info"]["version"]
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
        log.info("Could not check the latest yt-dlp version: %s", exc)
        return None
    return str(version) if version else None


def latest_yt_dlp(*, now: float | None = None) -> str | None:
    """Cached for 6 h (failures too, so an offline machine does not wait 3 s every call)."""
    global _latest_cache
    current = time.monotonic() if now is None else now
    with _latest_lock:
        if _latest_cache is not None and current - _latest_cache[0] < LATEST_TTL:
            return _latest_cache[1]
    version = fetch_latest_yt_dlp()
    with _latest_lock:
        _latest_cache = (current, version)
    return version


def clear_latest_cache() -> None:
    global _latest_cache
    with _latest_lock:
        _latest_cache = None


def download_dir_writable(settings: Settings) -> bool:
    try:
        ensure_writable_dir(settings.download_dir)
    except SettingsError:
        return False
    return True


def get_system_info(settings: Settings, *, check_latest: bool = True) -> SystemInfo:
    return SystemInfo(
        version=__version__,
        python=platform.python_version(),
        platform=f"{platform.system()} {platform.release()} ({platform.machine()})",
        yt_dlp=yt_dlp_status(),
        ffmpeg=ffmpeg_status("ffmpeg"),
        ffprobe=ffmpeg_status("ffprobe"),
        js_runtime=js_runtime_status(),
        gallery_dl=gallery_dl_status(),
        download_dir=settings.download_dir,
        download_dir_writable=download_dir_writable(settings),
        can_reveal=can_reveal(),
        latest_yt_dlp=latest_yt_dlp() if check_latest else None,
    )
