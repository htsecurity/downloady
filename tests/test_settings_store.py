from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from downloady.models import Preset, Settings
from downloady.settings_store import SettingsError, SettingsStore, ensure_writable_dir
from tests.conftest import Dirs


def make_store(dirs: Dirs) -> SettingsStore:
    return SettingsStore(dirs.config / "settings.json", dirs.downloads)


def test_defaults_when_no_file_and_download_dir_is_created(downloady_dirs: Dirs) -> None:
    store = make_store(downloady_dirs)

    settings = store.get()

    assert settings.download_dir == str(downloady_dirs.downloads)
    assert settings.concurrency == 3
    assert downloady_dirs.downloads.is_dir()


def test_save_round_trips_atomically(downloady_dirs: Dirs) -> None:
    store = make_store(downloady_dirs)
    target = downloady_dirs.downloads / "music"
    wanted = store.get().model_copy(
        update={"download_dir": str(target), "concurrency": 5, "default_preset": Preset.AUDIO_BEST}
    )

    saved = store.save(wanted)

    assert saved.download_dir == str(target.resolve())
    assert target.is_dir()
    reloaded = make_store(downloady_dirs).get()
    assert reloaded == saved
    leftovers = [p.name for p in downloady_dirs.config.iterdir() if p.name != "settings.json"]
    assert leftovers == []


def test_get_returns_copies(downloady_dirs: Dirs) -> None:
    store = make_store(downloady_dirs)
    first = store.get()
    first.subtitle_langs.append("fr")

    assert store.get().subtitle_langs == ["es", "en"]


def test_corrupt_file_falls_back_to_defaults(downloady_dirs: Dirs) -> None:
    downloady_dirs.config.mkdir(parents=True)
    (downloady_dirs.config / "settings.json").write_text("{not json")

    assert make_store(downloady_dirs).get().concurrency == 3


def test_invalid_values_fall_back_to_defaults(downloady_dirs: Dirs) -> None:
    downloady_dirs.config.mkdir(parents=True)
    (downloady_dirs.config / "settings.json").write_text(json.dumps({"concurrency": 99}))

    assert make_store(downloady_dirs).get().concurrency == 3


def test_file_without_download_dir_uses_default(downloady_dirs: Dirs) -> None:
    downloady_dirs.config.mkdir(parents=True)
    (downloady_dirs.config / "settings.json").write_text(json.dumps({"concurrency": 2}))

    settings = make_store(downloady_dirs).get()

    assert settings.concurrency == 2
    assert settings.download_dir == str(downloady_dirs.downloads)


def test_relative_download_dir_is_rejected(downloady_dirs: Dirs) -> None:
    store = make_store(downloady_dirs)

    with pytest.raises(SettingsError, match="absolute"):
        store.save(Settings(download_dir="relative/folder"))


@pytest.mark.skipif(os.name != "posix" or os.geteuid() == 0, reason="needs POSIX non-root")
def test_unwritable_download_dir_is_rejected(tmp_path: Path, downloady_dirs: Dirs) -> None:
    locked = tmp_path / "locked"
    locked.mkdir()
    locked.chmod(0o500)
    try:
        with pytest.raises(SettingsError, match="not writable"):
            make_store(downloady_dirs).save(Settings(download_dir=str(locked / "sub")))
    finally:
        locked.chmod(0o700)


def test_file_in_place_of_folder_is_rejected(tmp_path: Path) -> None:
    blocker = tmp_path / "file.txt"
    blocker.write_text("x")

    with pytest.raises(SettingsError):
        ensure_writable_dir(str(blocker))


def test_unusable_saved_dir_still_loads(downloady_dirs: Dirs, tmp_path: Path) -> None:
    blocker = tmp_path / "file.txt"
    blocker.write_text("x")
    downloady_dirs.config.mkdir(parents=True)
    (downloady_dirs.config / "settings.json").write_text(json.dumps({"download_dir": str(blocker)}))

    assert make_store(downloady_dirs).get().download_dir == str(blocker)


@pytest.mark.parametrize(
    "where",
    ["config", "data", "python", "hidden"],
)
def test_download_dir_refuses_app_python_and_hidden_folders(
    downloady_dirs: Dirs, tmp_path: Path, where: str
) -> None:
    """Defence in depth: whoever holds the token must not be able to point downloads at
    the app's own folders, the Python environment or hidden folders (.ssh, .config…)."""
    import sys

    targets = {
        "config": downloady_dirs.config / "inbox",
        "data": downloady_dirs.data / "inbox",
        "python": Path(sys.prefix) / "lib" / "downloady-test",
        "hidden": tmp_path / ".ssh",
    }

    with pytest.raises(SettingsError, match="not allowed"):
        ensure_writable_dir(str(targets[where]))
    assert not targets[where].exists() or where in {"config", "data"}


def test_templates_refuse_hidden_folders() -> None:
    from downloady.models import PathTemplates

    with pytest.raises(ValueError, match="hidden"):
        PathTemplates(file=".ssh")
    with pytest.raises(ValueError, match="hidden"):
        PathTemplates(video="Videos/.config/{title}")
    assert PathTemplates(file="Files/{platform}").file == "Files/{platform}"


def test_filesystem_root_is_refused_as_download_dir() -> None:
    with pytest.raises(SettingsError, match="not allowed"):
        ensure_writable_dir("/")


def test_sensitive_reason_covers_files_under_home_library(downloady_dirs: Dirs) -> None:
    import sys

    from downloady.safety import sensitive_reason

    if sys.platform == "darwin":
        assert sensitive_reason(Path.home() / "Library" / "LaunchAgents" / "x.plist")
    assert sensitive_reason(downloady_dirs.downloads / "Videos" / ".hidden" / "a.mp4")
    assert sensitive_reason(downloady_dirs.downloads / "Videos" / "a.mp4") is None
