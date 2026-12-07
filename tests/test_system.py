from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx

from downloady import system
from downloady.models import Settings
from downloady.system import fetch_latest_yt_dlp as real_fetch  # captured before conftest patches


@pytest.fixture(autouse=True)
def _fresh_cache() -> None:
    system.clear_latest_cache()


def test_ffmpeg_missing_is_reported_with_note(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(system.shutil, "which", lambda _name: None)

    status = system.ffmpeg_status()

    assert status.found is False and status.note and "ffmpeg" in status.note


def test_ffmpeg_version_is_parsed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(system.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(
        system, "_first_line", lambda _b, _f: "ffmpeg version 8.1 Copyright (c) 2000-2026"
    )

    status = system.ffmpeg_status()

    assert (status.found, status.version, status.path) == (True, "8.1", "/usr/bin/ffmpeg")


def test_first_line_handles_timeouts_and_missing_binaries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def slow(*_a: Any, **_k: Any) -> None:
        raise subprocess.TimeoutExpired(cmd="ffmpeg", timeout=2)

    monkeypatch.setattr(system.subprocess, "run", slow)

    assert system._first_line("ffmpeg", "-version") is None


def test_first_line_reads_real_binary() -> None:
    assert (system._first_line(sys.executable, "--version") or "").startswith("Python 3")


def test_js_runtime_found_via_package_or_path(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    deno = tmp_path / "deno"
    deno.write_text("")
    monkeypatch.setattr("deno.find_deno_bin", lambda: str(deno))
    monkeypatch.setattr(system, "_first_line", lambda _b, _f: "deno 2.9.8 (stable, release)")

    status = system.js_runtime_status()

    assert (status.found, status.version, status.path) == (True, "2.9.8", str(deno))


def test_js_runtime_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    def missing() -> str:
        raise FileNotFoundError("no deno")

    monkeypatch.setattr("deno.find_deno_bin", missing)
    monkeypatch.setattr(system.shutil, "which", lambda _name: None)

    status = system.js_runtime_status()

    assert status.found is False and status.note


@pytest.mark.parametrize(
    ("platform", "env", "expected"),
    [
        ("darwin", {}, True),
        ("win32", {}, True),
        ("darwin", {"DOWNLOADY_NO_REVEAL": "1"}, False),
        ("linux", {}, False),
        ("linux", {"DISPLAY": ":0"}, True),
        ("linux", {"WAYLAND_DISPLAY": "wayland-0"}, True),
    ],
)
def test_can_reveal(
    monkeypatch: pytest.MonkeyPatch, platform: str, env: dict[str, str], expected: bool
) -> None:
    monkeypatch.setattr(system.sys, "platform", platform)
    for name in ("DISPLAY", "WAYLAND_DISPLAY", "DOWNLOADY_NO_REVEAL"):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)

    assert system.can_reveal() is expected


@respx.mock
def test_fetch_latest_success() -> None:
    respx.get(system.PYPI_URL).mock(
        return_value=httpx.Response(200, json={"info": {"version": "2099.1.1"}})
    )

    assert real_fetch() == "2099.1.1"


@respx.mock
@pytest.mark.parametrize(
    "response",
    [httpx.Response(500), httpx.Response(200, text="not json"), httpx.Response(200, json={})],
)
def test_fetch_latest_failures_return_none(response: httpx.Response) -> None:
    respx.get(system.PYPI_URL).mock(return_value=response)

    assert real_fetch() is None


@respx.mock
def test_fetch_latest_timeout_returns_none() -> None:
    respx.get(system.PYPI_URL).mock(side_effect=httpx.ConnectTimeout("slow"))

    assert real_fetch() is None


def test_latest_is_cached_for_six_hours(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[int] = []

    def fake() -> str:
        calls.append(1)
        return "2099.1.1"

    monkeypatch.setattr(system, "fetch_latest_yt_dlp", fake)

    assert system.latest_yt_dlp(now=1000.0) == "2099.1.1"
    assert system.latest_yt_dlp(now=1000.0 + 3600) == "2099.1.1"
    assert system.latest_yt_dlp(now=1000.0 + system.LATEST_TTL + 1) == "2099.1.1"
    assert len(calls) == 2


def test_get_system_info(tmp_path: Path) -> None:
    info = system.get_system_info(Settings(download_dir=str(tmp_path / "lib")), check_latest=False)

    assert info.version == "0.1.0"
    assert info.yt_dlp.found and info.gallery_dl.found
    assert info.download_dir_writable is True
    assert info.latest_yt_dlp is None


def test_unwritable_download_dir_is_reported(tmp_path: Path) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("x")

    assert system.download_dir_writable(Settings(download_dir=str(blocker))) is False
