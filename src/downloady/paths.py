"""Where Downloady keeps its config, database, thumbnails and (by default) the library.

Every function reads the environment on each call so tests (and Docker) can point the
app somewhere else with ``DOWNLOADY_CONFIG_DIR`` / ``DOWNLOADY_DATA_DIR`` /
``DOWNLOADY_DOWNLOAD_DIR``.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

import platformdirs

APP_NAME = "downloady"
ENV_CONFIG_DIR = "DOWNLOADY_CONFIG_DIR"
ENV_DATA_DIR = "DOWNLOADY_DATA_DIR"
ENV_DOWNLOAD_DIR = "DOWNLOADY_DOWNLOAD_DIR"


def _from_env(name: str) -> Path | None:
    raw = os.environ.get(name, "").strip()
    return Path(raw).expanduser().resolve() if raw else None


def config_dir() -> Path:
    """Settings + pairing token."""
    return _from_env(ENV_CONFIG_DIR) or Path(platformdirs.user_config_dir(APP_NAME))


def data_dir() -> Path:
    """SQLite database + local thumbnails."""
    return _from_env(ENV_DATA_DIR) or Path(platformdirs.user_data_dir(APP_NAME))


def default_download_dir() -> Path:
    """Library root used when there is no saved setting."""
    return _from_env(ENV_DOWNLOAD_DIR) or (Path.home() / "Downloads" / "Downloady")


@dataclass(frozen=True)
class AppPaths:
    """Resolved storage locations for one running app (server or CLI)."""

    config_dir: Path
    data_dir: Path

    @classmethod
    def from_env(cls, *, config: Path | None = None, data: Path | None = None) -> AppPaths:
        return cls(config_dir=config or config_dir(), data_dir=data or data_dir())

    @property
    def settings_file(self) -> Path:
        return self.config_dir / "settings.json"

    @property
    def token_file(self) -> Path:
        return self.config_dir / "token"

    @property
    def db_file(self) -> Path:
        return self.data_dir / "downloady.db"

    @property
    def thumbs_dir(self) -> Path:
        return self.data_dir / "thumbs"

    def ensure(self) -> None:
        """Create the private directories (owner-only where the OS supports it)."""
        for folder in (self.config_dir, self.data_dir, self.thumbs_dir):
            folder.mkdir(parents=True, exist_ok=True, mode=0o700)
