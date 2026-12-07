from __future__ import annotations

import pytest

from tests.conftest import Api


def test_system_info_endpoint(api: Api) -> None:
    response = api.client.get("/api/system", headers=api.auth)

    assert response.status_code == 200
    body = response.json()
    assert body["version"] == "0.1.0"
    assert body["yt_dlp"]["found"] is True
    assert body["download_dir_writable"] is True
    assert body["latest_yt_dlp"] is None  # PyPI is patched out in tests


def test_system_needs_token(api: Api) -> None:
    assert api.client.get("/api/system").status_code == 401


def test_slow_pypi_lookup_is_cut_off(api: Api, monkeypatch: pytest.MonkeyPatch) -> None:
    import time

    from downloady import system
    from downloady.api import routes_system

    system.clear_latest_cache()
    monkeypatch.setattr(routes_system, "PYPI_TIMEOUT", 0.2)
    monkeypatch.setattr(system, "fetch_latest_yt_dlp", lambda: time.sleep(1) or "2099.1.1")
    started = time.monotonic()

    response = api.client.get("/api/system", headers=api.auth)

    assert response.json()["latest_yt_dlp"] is None
    assert time.monotonic() - started < 3.0


def test_latest_version_is_reported(api: Api, monkeypatch: pytest.MonkeyPatch) -> None:
    from downloady import system

    system.clear_latest_cache()
    monkeypatch.setattr(system, "fetch_latest_yt_dlp", lambda: "2099.1.1")

    assert api.client.get("/api/system", headers=api.auth).json()["latest_yt_dlp"] == "2099.1.1"
    system.clear_latest_cache()
