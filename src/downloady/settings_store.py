"""Load and save :class:`~downloady.models.Settings` as JSON in the config dir."""

from __future__ import annotations

import json
import logging
import os
import tempfile
import threading
from pathlib import Path

from pydantic import ValidationError

from downloady.models import Settings
from downloady.safety import sensitive_reason

log = logging.getLogger(__name__)


class SettingsError(Exception):
    """The settings cannot be applied (e.g. the download folder is not writable)."""


def check_cookies_file(raw: str | None) -> None:
    """A configured cookies.txt must be a readable Netscape cookie file. Raises SettingsError."""
    if not raw:
        return
    path = Path(raw).expanduser()
    try:
        with path.open("r", encoding="utf-8", errors="replace") as handle:
            head = handle.read(4096)
    except OSError as exc:
        raise SettingsError(f"cannot read the cookies file: {exc.strerror or exc}") from exc
    if "\t" not in head and "# Netscape HTTP Cookie File" not in head:
        raise SettingsError("the cookies file is not in Netscape cookies.txt format")


def refuse_sensitive_dir(folder: Path) -> None:
    """The download folder may not be hidden, a filesystem root, or inside the app's or
    Python's own folders (see :mod:`downloady.safety`)."""
    reason = sensitive_reason(folder)
    if reason:
        raise SettingsError(f"download_dir is not allowed: {reason}")


def ensure_writable_dir(raw: str) -> Path:
    """Create ``raw`` if needed and prove it is writable. Raises :class:`SettingsError`."""
    folder = Path(raw).expanduser()
    if not folder.is_absolute():
        raise SettingsError("download_dir must be an absolute path")
    refuse_sensitive_dir(folder)
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=folder, prefix=".downloady-write-test-"):
            pass
    except OSError as exc:
        raise SettingsError(f"download folder is not writable: {exc.strerror or exc}") from exc
    if not folder.is_dir():
        raise SettingsError("download_dir is not a folder")
    return folder.resolve()


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        tmp.replace(path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


class SettingsStore:
    """Thread-safe, cached settings file. Readers get copies; nobody mutates the cache."""

    def __init__(self, path: Path, default_download_dir: Path) -> None:
        self._path = path
        self._default_download_dir = default_download_dir
        self._lock = threading.Lock()
        self._cached: Settings | None = None

    @property
    def path(self) -> Path:
        return self._path

    def defaults(self) -> Settings:
        return Settings(download_dir=str(self._default_download_dir))

    def get(self) -> Settings:
        with self._lock:
            if self._cached is None:
                self._cached = self._load()
            return self._cached.model_copy(deep=True)

    def save(self, settings: Settings) -> Settings:
        """Validate, create the download folder, write atomically. Raises SettingsError."""
        folder = ensure_writable_dir(settings.download_dir)
        check_cookies_file(settings.cookies_file)
        normalised = settings.model_copy(update={"download_dir": str(folder)}, deep=True)
        payload = normalised.model_dump_json(indent=2)
        with self._lock:
            try:
                _atomic_write(self._path, payload + "\n")
            except OSError as exc:
                raise SettingsError(f"cannot write settings: {exc.strerror or exc}") from exc
            self._cached = normalised
        return normalised.model_copy(deep=True)

    def _load(self) -> Settings:
        settings = self._read_file() or self.defaults()
        try:
            ensure_writable_dir(settings.download_dir)
        except SettingsError as exc:
            log.warning("Download folder %s is not usable: %s", settings.download_dir, exc)
        return settings

    def _read_file(self) -> Settings | None:
        try:
            raw = self._path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return None
        except OSError as exc:
            log.warning("Cannot read %s (%s); using defaults", self._path, exc)
            return None
        try:
            data = json.loads(raw)
            if isinstance(data, dict) and "download_dir" not in data:
                data = {**data, "download_dir": str(self._default_download_dir)}
            return Settings.model_validate(data)
        except (ValueError, ValidationError) as exc:
            log.warning("Invalid settings file %s (%s); using defaults", self._path, exc)
            return None
