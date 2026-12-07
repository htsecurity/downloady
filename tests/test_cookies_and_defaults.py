"""Cookies.txt support and the default-preset rule (integration of the contract)."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from downloady.engines.gallery import base_command as gallery_argv
from downloady.engines.ytdlp_common import ReadOnlyCookiesYoutubeDL, base_params, cookie_params
from downloady.models import CreateJobsRequest, Preset, Settings
from downloady.settings_store import SettingsError, check_cookies_file
from tests.conftest import FakeRouter
from tests.test_jobs import harness

NETSCAPE = "# Netscape HTTP Cookie File\n.example.com\tTRUE\t/\tTRUE\t0\tname\tvalue\n"


def test_cookie_file_wins_over_browser(tmp_path: Path) -> None:
    cookies = tmp_path / "cookies.txt"
    settings = Settings(
        download_dir=str(tmp_path), cookies_file=str(cookies), cookies_from_browser="firefox"
    )

    params = cookie_params(settings)

    assert params == {"cookiefile": str(cookies)}
    assert "cookiesfrombrowser" not in base_params(settings)


def test_no_cookies_by_default(tmp_path: Path) -> None:
    assert cookie_params(Settings(download_dir=str(tmp_path))) == {}


def test_cookies_file_must_be_absolute(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="absolute"):
        Settings(download_dir=str(tmp_path), cookies_file="cookies.txt")
    assert Settings(download_dir=str(tmp_path), cookies_file="  ").cookies_file is None


def test_check_cookies_file_accepts_netscape_and_rejects_others(tmp_path: Path) -> None:
    good = tmp_path / "good.txt"
    good.write_text(NETSCAPE, encoding="utf-8")
    bad = tmp_path / "bad.txt"
    bad.write_text("not cookies at all", encoding="utf-8")

    check_cookies_file(str(good))
    check_cookies_file(None)
    with pytest.raises(SettingsError, match="Netscape"):
        check_cookies_file(str(bad))
    with pytest.raises(SettingsError, match="cannot read"):
        check_cookies_file(str(tmp_path / "missing.txt"))


def test_read_only_youtubedl_never_rewrites_the_cookie_file(tmp_path: Path) -> None:
    cookies = tmp_path / "cookies.txt"
    cookies.write_text(NETSCAPE, encoding="utf-8")
    before = cookies.read_bytes()

    with ReadOnlyCookiesYoutubeDL({"cookiefile": str(cookies), "quiet": True}) as ydl:
        ydl.cookiejar.clear()  # would empty the file if yt-dlp saved it on exit

    assert cookies.read_bytes() == before


def test_gallery_uses_cookie_file_read_only(tmp_path: Path) -> None:
    cookies = tmp_path / "cookies.txt"
    argv = gallery_argv(Settings(download_dir=str(tmp_path), cookies_file=str(cookies)))

    assert argv[argv.index("--cookies") + 1] == str(cookies)
    assert "cookies-update=false" in argv
    assert "--cookies-from-browser" not in argv


def test_omitted_preset_uses_the_default_preset(fake_router: FakeRouter) -> None:
    request = CreateJobsRequest(urls=["https://example.com/a"])
    assert request.preset is None

    async def scenario() -> list[Preset]:
        async with harness(fake_router, default_preset=Preset.VIDEO_COMPAT) as h:
            jobs = await h.manager.create_jobs(request)
            explicit = await h.manager.create_jobs(
                CreateJobsRequest(urls=["https://example.com/b"], preset=Preset.AUDIO_MP3)
            )
            return [jobs[0].preset, explicit[0].preset]

    assert asyncio.run(scenario()) == [Preset.VIDEO_COMPAT, Preset.AUDIO_MP3]


def test_music_http_caps_huge_bodies_while_streaming() -> None:
    import httpx
    import respx

    from downloady.engines.base import EngineError
    from downloady.music import http as music_http

    big = b"x" * (music_http.MAX_PAGE_BYTES + 1)
    with respx.mock:
        respx.get("https://cap.example/page").mock(return_value=httpx.Response(200, content=big))
        respx.get("https://cap.example/ok").mock(
            return_value=httpx.Response(200, json={"ok": True})
        )
        with httpx.Client() as client:
            with pytest.raises(EngineError, match="too large"):
                music_http.get_text(client, "https://cap.example/page")
            assert music_http.get_json(client, "https://cap.example/ok") == {"ok": True}
