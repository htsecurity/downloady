from __future__ import annotations

import socket
import time
import webbrowser
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import typer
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


OnStarted = Callable[[], None] | None


@pytest.fixture
def opened(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Every URL handed to the browser (the opener runs on a background thread)."""
    urls: list[str] = []

    def record(url: str) -> bool:
        urls.append(url)
        return True

    monkeypatch.setattr(webbrowser, "open", record)
    return urls


@pytest.fixture
def fake_server(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, int]]:
    """``run_server`` that binds nothing but reports a successful start."""
    started: list[tuple[str, int]] = []

    def run(host: str, port: int, on_started: OnStarted = None) -> None:
        started.append((host, port))
        if on_started is not None:
            on_started()

    monkeypatch.setattr(cli, "run_server", run)
    monkeypatch.setattr(cli, "in_container", lambda: False)
    return started


def wait_for_browser(opened: list[str]) -> None:
    deadline = time.monotonic() + 2
    while not opened and time.monotonic() < deadline:
        time.sleep(0.01)


def test_serve_prints_url_and_runs_uvicorn(
    fake_server: list[tuple[str, int]], downloady_dirs: Dirs
) -> None:
    result = runner.invoke(cli.app, ["serve", "--no-open", "--port", "9811"])

    token = (downloady_dirs.config / "token").read_text().strip()
    assert result.exit_code == 0
    assert "http://127.0.0.1:9811/" in result.output
    assert f"http://127.0.0.1:9811/#token={token}\n" in result.output  # one unwrapped line
    assert fake_server == [("127.0.0.1", 9811)]


def test_a_link_longer_than_the_terminal_stays_on_one_line(
    fake_server: list[tuple[str, int]], monkeypatch: pytest.MonkeyPatch
) -> None:
    token = "T" * 120  # the link is far wider than Rich's 80-column default for logs
    monkeypatch.setenv("DOWNLOADY_TOKEN", token)

    result = runner.invoke(cli.app, ["serve", "--no-open", "--port", "9814"])

    assert result.exit_code == 0
    assert f"\nhttp://127.0.0.1:9814/#token={token}\n" in result.output


def test_serve_opens_the_browser_at_the_pairing_link(
    fake_server: list[tuple[str, int]], opened: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DOWNLOADY_TOKEN", "fixed-token-0123456789")

    result = runner.invoke(cli.app, ["serve", "--port", "9813"])
    wait_for_browser(opened)

    assert result.exit_code == 0
    assert opened == ["http://127.0.0.1:9813/#token=fixed-token-0123456789"]


def test_serve_prints_and_opens_nothing_until_its_own_server_has_bound(
    monkeypatch: pytest.MonkeyPatch, opened: list[str]
) -> None:
    def bind_fails(_host: str, _port: int, on_started: OnStarted = None) -> None:
        raise SystemExit(3)  # what uvicorn does when the port is taken

    monkeypatch.setattr(cli, "run_server", bind_fails)
    monkeypatch.setattr(cli, "server_is_running", lambda _url: True)  # a squatter answers

    result = runner.invoke(cli.app, ["serve", "--port", "9814"])

    assert result.exit_code == 3
    assert "#token=" not in result.output
    assert "running at" not in result.output
    assert opened == []


def test_serve_on_a_port_another_process_holds_never_leaks_the_link(
    monkeypatch: pytest.MonkeyPatch, fake_router: FakeRouter, opened: list[str]
) -> None:
    monkeypatch.setattr("downloady.api.app.default_router", lambda: fake_router)
    monkeypatch.setattr(cli, "server_is_running", lambda _url: True)  # fake /api/health
    with socket.socket() as squatter:
        squatter.bind(("127.0.0.1", 0))
        squatter.listen()
        port = squatter.getsockname()[1]

        result = runner.invoke(cli.app, ["serve", "--port", str(port)])

    assert result.exit_code == 3
    assert "#token=" not in result.output
    assert opened == []


def test_server_reports_started_only_after_the_socket_is_bound() -> None:
    import asyncio

    import uvicorn

    from downloady.events import EventBus

    async def asgi(scope: Any, receive: Any, send: Any) -> None:
        return None

    seen: list[bool] = []
    config = uvicorn.Config(asgi, host="127.0.0.1", port=0, lifespan="off", log_level="error")

    def on_started() -> None:
        seen.append(server.started and bool(server.servers[0].sockets))
        server.should_exit = True

    server = cli._Server(config, EventBus(), on_started=on_started)
    asyncio.run(server.serve())

    assert seen == [True]


@pytest.mark.parametrize(
    ("token", "link"),
    [
        ("abc-_09", "http://127.0.0.1:1/#token=abc-_09"),
        ("a+b/c=d&e#f g", "http://127.0.0.1:1/#token=a%2Bb%2Fc%3Dd%26e%23f%20g"),
    ],
)
def test_pairing_link_puts_the_encoded_token_in_the_fragment(token: str, link: str) -> None:
    assert cli.pairing_link("http://127.0.0.1:1/", token) == link


@pytest.mark.parametrize("value", ["tiny-value", "a passphrase with spaces"])
@pytest.mark.parametrize("command", [["serve", "--no-open"], ["token"]])
def test_a_malformed_env_token_is_refused_with_a_clear_error(
    fake_server: list[tuple[str, int]],
    monkeypatch: pytest.MonkeyPatch,
    value: str,
    command: list[str],
) -> None:
    monkeypatch.setenv("DOWNLOADY_TOKEN", value)

    result = runner.invoke(cli.app, command)

    assert result.exit_code == 2
    assert "DOWNLOADY_TOKEN" in result.output
    assert value not in result.output
    assert result.exception is None or isinstance(result.exception, SystemExit)
    assert fake_server == []


EXPOSING_HOSTS = [
    "0.0.0.0",
    "::",
    "[::]",
    "0",
    "0.0",
    "0x0",
    "000.000.000.000",
    "::0",
    "[::0]",
    "0:0:0:0:0:0:0:0",
    "",
    "192.168.1.20",
    "fe80::1",
    "nas.local",
    "localhost.evil.com",
]


@pytest.mark.parametrize("host", EXPOSING_HOSTS)
def test_serve_refuses_any_non_loopback_bind_by_default(
    fake_server: list[tuple[str, int]], host: str
) -> None:
    with pytest.raises(typer.Exit) as exc:
        cli.check_bind(host, unsafe=False)

    assert exc.value.exit_code == 2


@pytest.mark.parametrize("host", ["0", "::0", "nas.local"])
def test_serve_command_refuses_other_wildcard_spellings(
    fake_server: list[tuple[str, int]], host: str
) -> None:
    result = runner.invoke(cli.app, ["serve", "--no-open", "--host", host])

    assert result.exit_code == 2
    assert "Refusing to bind" in result.output
    assert fake_server == []


@pytest.mark.parametrize(
    "host", ["127.0.0.1", "127.0.0.2", "::1", "[::1]", "localhost", "LOCALHOST"]
)
def test_loopback_binds_need_no_flag_and_print_no_warning(
    fake_server: list[tuple[str, int]], host: str
) -> None:
    result = runner.invoke(cli.app, ["serve", "--no-open", "--host", host])

    assert result.exit_code == 0, result.output
    assert "Warning" not in result.output and "Refusing" not in result.output


def test_serve_all_interfaces_with_allowlist_or_flag(
    fake_server: list[tuple[str, int]], monkeypatch: pytest.MonkeyPatch
) -> None:
    flagged = runner.invoke(cli.app, ["serve", "--no-open", "--host", "0.0.0.0", cli.UNSAFE_FLAG])
    monkeypatch.setenv("DOWNLOADY_ALLOWED_HOSTS", "nas.local")
    allowlisted = runner.invoke(cli.app, ["serve", "--no-open", "--host", "0.0.0.0"])

    assert flagged.exit_code == 0 and allowlisted.exit_code == 0
    assert "Warning" in flagged.output
    assert len(fake_server) == 2


def test_container_bind_prints_a_neutral_note_instead_of_the_warning(
    fake_server: list[tuple[str, int]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli, "in_container", lambda: True)

    result = runner.invoke(cli.app, ["serve", "--no-open", "--host", "0.0.0.0", cli.UNSAFE_FLAG])

    assert result.exit_code == 0
    assert "Warning" not in result.output
    assert "where Docker publishes" in " ".join(result.output.split())


def test_in_container_reads_the_image_marker(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(cli, "DOCKERENV_FILE", tmp_path / "missing")
    monkeypatch.delenv("DOWNLOADY_IN_CONTAINER", raising=False)
    outside = cli.in_container()
    monkeypatch.setenv("DOWNLOADY_IN_CONTAINER", "1")
    marked = cli.in_container()
    monkeypatch.delenv("DOWNLOADY_IN_CONTAINER")
    (tmp_path / "dockerenv").touch()
    monkeypatch.setattr(cli, "DOCKERENV_FILE", tmp_path / "dockerenv")
    dockerenv = cli.in_container()

    assert (outside, marked, dockerenv) == (False, True, True)


def test_no_args_reuses_running_server_with_the_plain_url(
    fake_server: list[tuple[str, int]],
    monkeypatch: pytest.MonkeyPatch,
    opened: list[str],
    downloady_dirs: Dirs,
) -> None:
    monkeypatch.setattr(cli, "server_is_running", lambda _url: True)

    result = runner.invoke(cli.app, [])

    assert result.exit_code == 0
    assert "already running" in result.output
    assert "downloady token" in result.output
    assert "#token=" not in result.output
    assert opened == ["http://127.0.0.1:9797/"]
    assert not (downloady_dirs.config / "token").exists()  # never read or created here
    assert fake_server == []


def test_no_args_starts_server_when_none_runs(
    fake_server: list[tuple[str, int]], monkeypatch: pytest.MonkeyPatch, opened: list[str]
) -> None:
    monkeypatch.setattr(cli, "server_is_running", lambda _url: False)
    monkeypatch.setenv("DOWNLOADY_PORT", "9812")

    result = runner.invoke(cli.app, [])
    wait_for_browser(opened)

    assert result.exit_code == 0
    assert fake_server == [("127.0.0.1", 9812)]
    assert len(opened) == 1 and opened[0].startswith("http://127.0.0.1:9812/#token=")


def test_no_args_treats_a_blank_host_variable_as_unset(
    fake_server: list[tuple[str, int]], monkeypatch: pytest.MonkeyPatch, opened: list[str]
) -> None:
    monkeypatch.setattr(cli, "server_is_running", lambda _url: False)
    monkeypatch.setenv("DOWNLOADY_HOST", "")
    monkeypatch.setenv("DOWNLOADY_PORT", "9815")

    result = runner.invoke(cli.app, [])
    wait_for_browser(opened)

    assert result.exit_code == 0
    assert fake_server == [("127.0.0.1", 9815)]


@pytest.mark.parametrize(
    ("host", "url"),
    [
        ("127.0.0.1", "http://127.0.0.1:1/"),
        ("0.0.0.0", "http://127.0.0.1:1/"),
        ("0", "http://127.0.0.1:1/"),
        ("::", "http://127.0.0.1:1/"),
        ("::0", "http://127.0.0.1:1/"),
        ("[::]", "http://127.0.0.1:1/"),
        ("", "http://127.0.0.1:1/"),
        ("::1", "http://[::1]:1/"),
        ("[::1]", "http://[::1]:1/"),
        ("localhost", "http://localhost:1/"),
        ("192.168.1.20", "http://192.168.1.20:1/"),
    ],
)
def test_browser_url(host: str, url: str) -> None:
    assert cli.browser_url(host, 1) == url


def test_server_is_running_false_when_nothing_listens() -> None:
    assert cli.server_is_running("http://127.0.0.1:9/") is False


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
    monkeypatch.setattr(cli.console, "_width", 40)  # narrower than the path: it must not wrap

    result = runner.invoke(cli.app, ["get", "https://example.com/ok/1"])

    assert result.exit_code == 0
    assert "Clip [abc123].mp4" in result.output
    saved = next(line for line in result.output.splitlines() if line.startswith("saved "))
    assert saved.endswith("Clip [abc123].mp4")  # the whole path on one line, ready to copy
