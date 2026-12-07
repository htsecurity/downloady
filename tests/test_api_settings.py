from __future__ import annotations

import os
from pathlib import Path

import pytest

from tests.conftest import Api, Dirs


def test_get_settings_defaults(api: Api, downloady_dirs: Dirs) -> None:
    response = api.client.get("/api/settings", headers=api.auth)

    assert response.status_code == 200
    assert response.json()["download_dir"] == str(downloady_dirs.downloads)


def test_put_settings_creates_folder_and_persists(api: Api, tmp_path: Path) -> None:
    current = api.client.get("/api/settings", headers=api.auth).json()
    target = tmp_path / "new-library"

    response = api.client.put(
        "/api/settings",
        json={**current, "download_dir": str(target), "concurrency": 2},
        headers=api.auth,
    )

    assert response.status_code == 200
    assert response.json()["concurrency"] == 2
    assert target.is_dir()
    assert api.client.get("/api/settings", headers=api.auth).json()["download_dir"] == str(
        target.resolve()
    )


def test_put_invalid_values_is_422(api: Api) -> None:
    current = api.client.get("/api/settings", headers=api.auth).json()

    bad_concurrency = api.client.put(
        "/api/settings", json={**current, "concurrency": 50}, headers=api.auth
    )
    bad_template = api.client.put(
        "/api/settings",
        json={**current, "templates": {**current["templates"], "video": "../{title}"}},
        headers=api.auth,
    )
    relative = api.client.put(
        "/api/settings", json={**current, "download_dir": "relative/dir"}, headers=api.auth
    )

    assert bad_concurrency.status_code == 422
    assert bad_template.status_code == 422
    assert relative.status_code == 422


@pytest.mark.skipif(os.name != "posix" or os.geteuid() == 0, reason="needs POSIX non-root")
def test_put_unwritable_folder_is_422(api: Api, tmp_path: Path) -> None:
    locked = tmp_path / "locked"
    locked.mkdir()
    locked.chmod(0o500)
    current = api.client.get("/api/settings", headers=api.auth).json()
    try:
        response = api.client.put(
            "/api/settings",
            json={**current, "download_dir": str(locked / "x")},
            headers=api.auth,
        )
    finally:
        locked.chmod(0o700)

    assert response.status_code == 422
    assert "not writable" in response.json()["detail"]
