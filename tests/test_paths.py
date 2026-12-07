from __future__ import annotations

from pathlib import Path

import pytest

from downloady import paths
from tests.conftest import Dirs


def test_env_overrides_are_used(downloady_dirs: Dirs) -> None:
    assert paths.config_dir() == downloady_dirs.config.resolve()
    assert paths.data_dir() == downloady_dirs.data.resolve()
    assert paths.default_download_dir() == downloady_dirs.downloads.resolve()


def test_platformdirs_defaults_without_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("DOWNLOADY_CONFIG_DIR", "DOWNLOADY_DATA_DIR", "DOWNLOADY_DOWNLOAD_DIR"):
        monkeypatch.delenv(name)

    assert "downloady" in str(paths.config_dir()).lower()
    assert "downloady" in str(paths.data_dir()).lower()
    assert paths.default_download_dir() == Path.home() / "Downloads" / "Downloady"


def test_blank_env_value_falls_back_to_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DOWNLOADY_DOWNLOAD_DIR", "   ")

    assert paths.default_download_dir() == Path.home() / "Downloads" / "Downloady"


def test_app_paths_layout_and_ensure(tmp_path: Path) -> None:
    app_paths = paths.AppPaths.from_env(config=tmp_path / "c", data=tmp_path / "d")

    app_paths.ensure()

    assert app_paths.settings_file == tmp_path / "c" / "settings.json"
    assert app_paths.token_file == tmp_path / "c" / "token"
    assert app_paths.db_file == tmp_path / "d" / "downloady.db"
    assert app_paths.thumbs_dir.is_dir()
    assert (tmp_path / "c").is_dir()
