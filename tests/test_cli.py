from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from downloady import cli
from downloady.db import Database
from downloady.models import MediaKind, SystemInfo, ToolStatus
from downloady.paths import AppPaths
from tests.conftest import Dirs, FakeRouter

runner = CliRunner()


@pytest.fixture
def use_fake_router(monkeypatch: pytest.MonkeyPatch, fake_router: FakeRouter) -> FakeRouter:
    monkeypatch.setattr(cli, "make_router", lambda: fake_router)
    monkeypatch.setattr(cli, "POLL_SECONDS", 0.02)
    return fake_router


def system_info(**overrides: Any) -> SystemInfo:
    tool = ToolStatus(name="x", found=True, version="1", path="/bin/x")
    base: dict[str, Any] = {
        "version": "0.1.0",
        "python": "3.13",
        "platform": "Test OS",
        "yt_dlp": tool.model_copy(update={"name": "yt-dlp", "version": "2026.12.06"}),
        "ffmpeg": tool.model_copy(update={"name": "ffmpeg"}),
        "ffprobe": tool.model_copy(update={"name": "ffprobe"}),
        "js_runtime": tool.model_copy(update={"name": "deno"}),
        "gallery_dl": tool.model_copy(update={"name": "gallery-dl"}),
        "download_dir": "/tmp/dl",
        "download_dir_writable": True,
        "can_reveal": True,
        "latest_yt_dlp": "2026.12.06",
    }
    return SystemInfo.model_validate({**base, **overrides})


def test_version() -> None:
    result = runner.invoke(cli.app, ["--version"])

    assert result.exit_code == 0
    assert result.output.strip() == "downloady 0.1.0"


def test_token_is_stable_and_private(downloady_dirs: Dirs) -> None:
    first = runner.invoke(cli.app, ["token"])
    second = runner.invoke(cli.app, ["token"])

    assert first.exit_code == 0
    assert first.output == second.output
    assert (downloady_dirs.config / "token").read_text().strip() == first.output.strip()


def test_doctor_healthy(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "get_system_info", lambda _s: system_info())

    result = runner.invoke(cli.app, ["doctor"])

    assert result.exit_code == 0
    assert "ffmpeg" in result.output and "OK" in result.output
    assert "brew install ffmpeg" not in result.output


def test_doctor_missing_ffmpeg_shows_hints_and_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    missing = ToolStatus(name="ffmpeg", found=False, note="Needed to merge")
    info = system_info(ffmpeg=missing, latest_yt_dlp="2099.1.1")
    monkeypatch.setattr(cli, "get_system_info", lambda _s: info)

    result = runner.invoke(cli.app, ["doctor"])

    assert result.exit_code == 1
    assert "MISSING" in result.output
    assert "brew install ffmpeg" in result.output
    assert "2099.1.1" in result.output


def test_get_downloads_and_exits_zero(use_fake_router: FakeRouter, downloady_dirs: Dirs) -> None:
    result = runner.invoke(cli.app, ["get", "https://example.com/ok/1", "--max-height", "720"])

    assert result.exit_code == 0, result.output
    assert "saved" in result.output
    db = Database(AppPaths.from_env().db_file)
    [job], _ = db.list_jobs()
    db.close()
    assert job.options.max_height == 720 and job.status == "completed"


def test_get_collection_waits_for_children_and_fails_if_one_fails(
    use_fake_router: FakeRouter,
) -> None:
    playlist = "https://example.com/playlist/1"
    use_fake_router.collections[playlist] = [
        "https://example.com/ok/a",
        "https://example.com/fail/unavailable/b",
    ]
    use_fake_router.collection_kind = MediaKind.MUSIC

    result = runner.invoke(cli.app, ["get", playlist, "--preset", "audio_best"])

    assert result.exit_code == 1, result.output
    assert sorted(use_fake_router.engine.calls) == sorted(use_fake_router.collections[playlist])
    assert "failed" in result.output


def test_get_twice_reports_existing_file(use_fake_router: FakeRouter) -> None:
    runner.invoke(cli.app, ["get", "https://example.com/ok/1"])

    again = runner.invoke(cli.app, ["get", "https://example.com/ok/1"])

    assert again.exit_code == 0
    assert "already in library" in again.output
    assert use_fake_router.engine.calls == ["https://example.com/ok/1"]


def test_get_rejects_invalid_input(use_fake_router: FakeRouter) -> None:
    bad_url = runner.invoke(cli.app, ["get", "ftp://example.com/file"])
    bad_height = runner.invoke(cli.app, ["get", "https://example.com/ok/1", "--max-height", "123"])
    bad_preset = runner.invoke(cli.app, ["get", "https://example.com/ok/1", "--preset", "4k"])

    assert bad_url.exit_code == 2
    assert bad_height.exit_code == 2
    assert bad_preset.exit_code == 2
    assert use_fake_router.engine.calls == []


def test_get_does_not_resume_server_jobs(use_fake_router: FakeRouter) -> None:
    from downloady.models import Job

    paths = AppPaths.from_env()
    paths.ensure()
    seed = Database(paths.db_file)
    seed.insert_job(Job(id="server", url="https://example.com/ok/server"))
    seed.close()

    result = runner.invoke(cli.app, ["get", "https://example.com/ok/1"])

    assert result.exit_code == 0
    assert use_fake_router.engine.calls == ["https://example.com/ok/1"]


# --------------------------------------------------------------------------- serve


@pytest.fixture
def fake_server(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, int]]:
    started: list[tuple[str, int]] = []
    monkeypatch.setattr(cli, "run_server", lambda host, port: started.append((host, port)))
    monkeypatch.setattr(cli, "_open_when_ready", lambda _url: None)
    return started


def test_serve_prints_url_and_runs_uvicorn(fake_server: list[tuple[str, int]]) -> None:
    result = runner.invoke(cli.app, ["serve", "--no-open", "--port", "9811"])

    assert result.exit_code == 0
    assert "http://127.0.0.1:9811/" in result.output
    assert fake_server == [("127.0.0.1", 9811)]


@pytest.mark.parametrize("host", ["0.0.0.0", "::"])
def test_serve_refuses_all_interfaces_by_default(
    fake_server: list[tuple[str, int]], host: str
) -> None:
    result = runner.invoke(cli.app, ["serve", "--no-open", "--host", host])

    assert result.exit_code == 2
    assert fake_server == []


def test_serve_all_interfaces_with_allowlist_or_flag(
    fake_server: list[tuple[str, int]], monkeypatch: pytest.MonkeyPatch
) -> None:
    flagged = runner.invoke(cli.app, ["serve", "--no-open", "--host", "0.0.0.0", cli.UNSAFE_FLAG])
    monkeypatch.setenv("DOWNLOADY_ALLOWED_HOSTS", "nas.local")
    allowlisted = runner.invoke(cli.app, ["serve", "--no-open", "--host", "0.0.0.0"])

    assert flagged.exit_code == 0 and allowlisted.exit_code == 0
    assert "Warning" in flagged.output
    assert len(fake_server) == 2


def test_no_args_reuses_running_server(
    fake_server: list[tuple[str, int]], monkeypatch: pytest.MonkeyPatch
) -> None:
    opened: list[str] = []
    monkeypatch.setattr(cli, "server_is_running", lambda _url: True)
    monkeypatch.setattr(cli.webbrowser, "open", lambda url: opened.append(url))

    result = runner.invoke(cli.app, [])

    assert result.exit_code == 0
    assert "already running" in result.output
    assert opened == ["http://127.0.0.1:9797/"]
    assert fake_server == []


def test_no_args_starts_server_when_none_runs(
    fake_server: list[tuple[str, int]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli, "server_is_running", lambda _url: False)
    monkeypatch.setenv("DOWNLOADY_PORT", "9812")

    result = runner.invoke(cli.app, [])

    assert result.exit_code == 0
    assert fake_server == [("127.0.0.1", 9812)]


@pytest.mark.parametrize(
    ("host", "url"),
    [
        ("127.0.0.1", "http://127.0.0.1:1/"),
        ("0.0.0.0", "http://127.0.0.1:1/"),
        ("::1", "http://[::1]:1/"),
        ("localhost", "http://localhost:1/"),
    ],
)
def test_browser_url(host: str, url: str) -> None:
    assert cli.browser_url(host, 1) == url


def test_server_is_running_false_when_nothing_listens() -> None:
    assert cli.server_is_running("http://127.0.0.1:9/") is False


def test_open_when_ready_opens_browser(monkeypatch: pytest.MonkeyPatch) -> None:
    opened: list[str] = []
    monkeypatch.setattr(cli, "server_is_running", lambda _url: True)
    monkeypatch.setattr(cli.webbrowser, "open", lambda url: opened.append(url))

    cli._open_when_ready("http://127.0.0.1:1/")

    assert opened == ["http://127.0.0.1:1/"]


def test_main_entry_point(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr("sys.argv", ["downloady", "--version"])

    with pytest.raises(SystemExit) as exc:
        cli.main()

    assert exc.value.code == 0


def test_exit_signal_ends_event_streams_before_shutdown() -> None:
    import asyncio
    import signal

    import uvicorn

    from downloady.events import EventBus

    async def scenario() -> None:
        bus = EventBus()
        sub = bus.subscribe()
        server = cli._Server(uvicorn.Config(app=lambda *_a: None), bus)

        server.handle_exit(signal.SIGINT, None)

        assert await asyncio.wait_for(sub.get(), 1) is None
        assert server.should_exit

    asyncio.run(scenario())


def test_run_server_builds_the_real_app(
    monkeypatch: pytest.MonkeyPatch, fake_router: FakeRouter
) -> None:
    configs: list[Any] = []
    monkeypatch.setattr("downloady.api.app.default_router", lambda: fake_router)
    monkeypatch.setattr(cli._Server, "run", lambda self: configs.append(self.config))

    cli.run_server("127.0.0.1", 9813)

    [config] = configs
    config.app.state.downloady.db.close()  # never started, so its lifespan did not close it
    assert (config.host, config.port, config.log_level) == ("127.0.0.1", 9813, "warning")


@pytest.mark.parametrize(
    ("latest", "current", "hint"),
    [
        ("2026.12.6", "2026.12.06", False),
        ("2026.12.10", "2026.12.06", True),
        ("2026.1.1", "2026.12.06", False),
    ],
)
def test_doctor_upgrade_hint_compares_versions_numerically(
    monkeypatch: pytest.MonkeyPatch, latest: str, current: str, hint: bool
) -> None:
    yt_dlp = ToolStatus(name="yt-dlp", found=True, version=current)
    monkeypatch.setattr(
        cli, "get_system_info", lambda _s: system_info(yt_dlp=yt_dlp, latest_yt_dlp=latest)
    )

    result = runner.invoke(cli.app, ["doctor"])

    assert ("is available" in result.output) is hint


def test_get_prints_bracketed_names_literally(
    use_fake_router: FakeRouter, monkeypatch: pytest.MonkeyPatch
) -> None:
    from downloady.engines.base import DownloadContext
    from downloady.models import NewLibraryItem

    real_write = use_fake_router.engine._write

    def bracketed(ctx: DownloadContext) -> NewLibraryItem:
        item = real_write(ctx)
        target = Path(item.file_path).with_name("Clip [abc123].mp4")
        Path(item.file_path).rename(target)
        return item.model_copy(update={"file_path": str(target), "title": "Clip [abc123]"})

    monkeypatch.setattr(use_fake_router.engine, "_write", bracketed)

    result = runner.invoke(cli.app, ["get", "https://example.com/ok/1"])

    assert result.exit_code == 0
    assert "Clip [abc123].mp4" in result.output
