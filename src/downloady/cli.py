"""``downloady`` command line: serve the app, download headless, diagnose, pair."""

from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import os
import socket
import threading
import webbrowser
from collections.abc import Callable, Sequence
from pathlib import Path
from types import FrameType
from typing import Annotated
from urllib.parse import quote

import httpx
import typer
import uvicorn
from pydantic import ValidationError
from rich.console import Console
from rich.markup import escape
from rich.progress import BarColumn, Progress, TaskID, TextColumn
from rich.table import Table

from downloady import __version__
from downloady.db import Database
from downloady.events import EventBus
from downloady.jobs import JobManager, Router
from downloady.models import (
    FINISHED_STATUSES,
    CreateJobsRequest,
    Job,
    JobOptions,
    JobStatus,
    Preset,
    SystemInfo,
    ToolStatus,
)
from downloady.paths import AppPaths, default_download_dir
from downloady.security import ENV_ALLOWED_HOSTS, InvalidTokenError, load_or_create_token
from downloady.settings_store import SettingsStore
from downloady.system import get_system_info

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 9797
LOCALHOST = "localhost"
POLL_SECONDS = 0.2
UNSAFE_FLAG = "--i-know-what-im-doing"
ENV_IN_CONTAINER = "DOWNLOADY_IN_CONTAINER"  # set by docker/Dockerfile
DOCKERENV_FILE = Path("/.dockerenv")
FFMPEG_HINTS = (
    "macOS: brew install ffmpeg",
    "Debian/Ubuntu: sudo apt install ffmpeg",
    "Fedora: sudo dnf install ffmpeg",
    "Windows: winget install Gyan.FFmpeg",
)

console = Console(highlight=False)
err_console = Console(stderr=True, highlight=False)
app = typer.Typer(
    name="downloady",
    help="Free, local downloader for YouTube, Spotify and 1800+ sites.",
    add_completion=False,
    no_args_is_help=False,
)

HostOption = Annotated[
    str, typer.Option("--host", envvar="DOWNLOADY_HOST", help="Address to bind.")
]
PortOption = Annotated[int, typer.Option("--port", envvar="DOWNLOADY_PORT", min=1, max=65535)]


def make_router() -> Router:
    """The real engines. Tests replace this function."""
    from downloady.api.app import default_router

    return default_router()


# --------------------------------------------------------------------------- serve


IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address
OnStarted = Callable[[], None]


def _parse_address(host: str) -> IPAddress | None:
    """``host`` as the resolver reads a numeric address (``"0"``, ``"0x0"``, ``"[::]"``,
    ``"fe80::1%en0"``); ``None`` for a host name."""
    name = host.strip()
    if name.startswith("[") and name.endswith("]"):
        name = name[1:-1]
    try:
        return ipaddress.ip_address(name.split("%", 1)[0])
    except ValueError:
        pass
    try:  # legacy IPv4 spellings that inet_aton (and so the bind) accepts
        return ipaddress.IPv4Address(socket.inet_aton(name))
    except OSError:
        return None


def binds_all_interfaces(host: str) -> bool:
    """Every spelling of the wildcard address, including the empty host."""
    address = _parse_address(host)
    return not host.strip() or (address is not None and address.is_unspecified)


def exposes_api(host: str) -> bool:
    """Anything but a loopback address or ``localhost`` can be reached from elsewhere."""
    if host.strip().lower() == LOCALHOST:
        return False
    address = _parse_address(host)
    return address is None or not address.is_loopback


def in_container() -> bool:
    return os.environ.get(ENV_IN_CONTAINER) == "1" or DOCKERENV_FILE.exists()


def browser_url(host: str, port: int) -> str:
    if binds_all_interfaces(host):
        host = DEFAULT_HOST
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    return f"http://{host}:{port}/"


def pairing_link(url: str, token: str) -> str:
    """``url`` plus ``#token=<token>``: the fragment is never sent to the server or in a
    Referer, and the UI removes it from the address bar after storing the token."""
    return f"{url}#token={quote(token, safe='')}"


def _load_token() -> str:
    """The pairing token, or a clean exit when ``DOWNLOADY_TOKEN`` is malformed."""
    try:
        return load_or_create_token(AppPaths.from_env().token_file)
    except InvalidTokenError as exc:
        err_console.print(f"[red]Invalid token:[/red] {escape(str(exc))}")
        raise typer.Exit(2) from exc


def check_bind(host: str, unsafe: bool) -> None:
    """Refuse to expose the API to the network unless explicitly configured."""
    if not exposes_api(host):
        return
    shown = escape(host) if host.strip() else "an empty host (all interfaces)"
    if not os.environ.get(ENV_ALLOWED_HOSTS, "").strip() and not unsafe:
        err_console.print(
            f"[red]Refusing to bind {shown}:[/red] this exposes the Downloady API to your "
            f"local network. Set {ENV_ALLOWED_HOSTS} to the host names you will use, or pass "
            f"{UNSAFE_FLAG}."
        )
        raise typer.Exit(2)
    if in_container():
        err_console.print(
            f"Listening on {shown} inside the container: the port is only reachable where "
            "Docker publishes it (the bundled compose.yaml publishes 127.0.0.1 only)."
        )
        return
    err_console.print(
        f"[yellow]Warning:[/yellow] binding {shown} exposes the API to your local network. "
        "Anyone who has the pairing token can download files to this machine."
    )


def server_is_running(url: str) -> bool:
    """Something on ``url`` answers like Downloady. Unauthenticated: never hand it the token."""
    try:
        response = httpx.get(f"{url}api/health", timeout=1.0)
        return response.status_code == 200 and response.json().get("app") == "downloady"
    except (httpx.HTTPError, ValueError):
        return False


def _open_in_background(url: str) -> None:
    """``webbrowser.open`` can block (osascript, xdg-open): keep it off the event loop."""
    threading.Thread(target=webbrowser.open, args=(url,), daemon=True).start()


class _Server(uvicorn.Server):
    """Ends open SSE streams as soon as Ctrl+C arrives, so shutdown is not held up by
    browsers that keep ``/api/events`` open (uvicorn waits for connections first).
    ``on_started`` runs once this process has bound its socket: a bind failure exits
    inside ``startup`` first, so it never runs for a port someone else holds."""

    def __init__(
        self, config: uvicorn.Config, events: EventBus, on_started: OnStarted | None = None
    ) -> None:
        super().__init__(config)
        self._events = events
        self._on_started = on_started

    async def startup(self, sockets: list[socket.socket] | None = None) -> None:
        await super().startup(sockets=sockets)
        if self.started and self._on_started is not None:
            self._on_started()

    def handle_exit(self, sig: int, frame: FrameType | None) -> None:
        self._events.close()
        super().handle_exit(sig, frame)


def run_server(host: str, port: int, on_started: OnStarted | None = None) -> None:
    from downloady.api.app import create_app
    from downloady.api.deps import AppState

    app = create_app()
    state: AppState = app.state.downloady
    config = uvicorn.Config(
        app,
        host=host,
        port=port,
        log_level="warning",
        timeout_graceful_shutdown=3,
        server_header=False,
        proxy_headers=False,
    )
    _Server(config, state.events, on_started).run()


def _announce(url: str, link: str, *, open_browser: bool) -> OnStarted:
    def started() -> None:
        console.print(f"Downloady {__version__} running at [bold]{url}[/bold]  (Ctrl+C to stop)")
        console.print("Open this link to connect the web interface (it contains your token):")
        console.print(link, markup=False, soft_wrap=True)  # one line, even in narrow logs
        if open_browser:
            _open_in_background(link)

    return started


def _serve(host: str, port: int, *, open_browser: bool, reuse: bool, unsafe: bool) -> None:
    check_bind(host, unsafe)
    url = browser_url(host, port)
    if reuse and server_is_running(url):
        # Unauthenticated check: whatever answers gets the plain URL, never the token.
        console.print(f"Downloady is already running at [bold]{url}[/bold]")
        console.print(
            "If this browser is not connected yet, paste the code from `downloady token`.",
            markup=False,
        )
        if open_browser:
            webbrowser.open(url)
        return
    link = pairing_link(url, _load_token())
    run_server(host, port, _announce(url, link, open_browser=open_browser))


def _version(value: bool) -> None:
    if value:
        typer.echo(f"downloady {__version__}")
        raise typer.Exit


@app.callback(invoke_without_command=True)
def root(
    ctx: typer.Context,
    _version_flag: Annotated[
        bool,
        typer.Option("--version", callback=_version, is_eager=True, help="Show the version."),
    ] = False,
) -> None:
    """Without a command: start the app (or reuse the running one) and open the browser."""
    if ctx.invoked_subcommand is None:
        host = os.environ.get("DOWNLOADY_HOST") or DEFAULT_HOST  # blank means unset, as in `serve`
        port = int(os.environ.get("DOWNLOADY_PORT", DEFAULT_PORT))
        _serve(host, port, open_browser=True, reuse=True, unsafe=False)


@app.command()
def serve(
    host: HostOption = DEFAULT_HOST,
    port: PortOption = DEFAULT_PORT,
    no_open: Annotated[bool, typer.Option("--no-open", help="Do not open the browser.")] = False,
    unsafe: Annotated[
        bool,
        typer.Option(UNSAFE_FLAG, help="Allow binding all interfaces without an allowlist."),
    ] = False,
) -> None:
    """Start the local server."""
    _serve(host, port, open_browser=not no_open, reuse=False, unsafe=unsafe)


# --------------------------------------------------------------------------- get


def _label(job: Job, indent: bool) -> str:
    text = job.title or job.url
    text = text if len(text) <= 60 else text[:57] + "..."
    return escape(f"  {text}" if indent else text)


def _status_text(job: Job) -> str:
    if job.status == JobStatus.FAILED:
        return f"[red]failed ({job.error_code or 'unknown'})[/red]"
    if job.status == JobStatus.RUNNING and job.is_collection:
        return f"{job.children_done + job.children_failed}/{job.children_total}"
    if job.status == JobStatus.RUNNING and job.phase is not None:
        return job.phase.value
    return job.status.value


def _visible_jobs(manager: JobManager, db: Database, top_ids: Sequence[str]) -> list[Job]:
    jobs: list[Job] = []
    for job_id in top_ids:
        job = db.get_job(job_id)
        if job is None:
            continue
        jobs.extend(manager.fresh([job]))
        if job.is_collection:
            jobs.extend(manager.fresh(db.children(job_id)))
    return jobs


def _render(progress: Progress, rows: dict[str, TaskID], jobs: Sequence[Job]) -> None:
    for job in jobs:
        label = _label(job, indent=job.parent_id is not None)
        if job.id not in rows:
            rows[job.id] = progress.add_task(label, total=1.0, status="")
        progress.update(
            rows[job.id], description=label, completed=job.progress, status=_status_text(job)
        )


async def _watch(manager: JobManager, db: Database, top_ids: Sequence[str]) -> list[Job]:
    columns = (
        TextColumn("{task.description}"),
        BarColumn(),
        TextColumn("{task.percentage:>3.0f}%"),
        TextColumn("{task.fields[status]}"),
    )
    rows: dict[str, TaskID] = {}
    with Progress(*columns, console=console, transient=False) as progress:
        while True:
            jobs = _visible_jobs(manager, db, top_ids)
            _render(progress, rows, jobs)
            if all(j.status in FINISHED_STATUSES for j in jobs if j.parent_id is None):
                return jobs
            await asyncio.sleep(POLL_SECONDS)


def _summarize(db: Database, jobs: Sequence[Job]) -> int:
    failed = [j for j in jobs if j.status == JobStatus.FAILED]
    labels = {
        JobStatus.COMPLETED: "[green]saved[/green]",
        JobStatus.SKIPPED: "[yellow]already in library[/yellow]",
    }
    for job in jobs:
        label = labels.get(job.status)
        for item_id in job.library_item_ids if label else []:
            item = db.get_item(item_id)
            if item is not None:
                # One line even in narrow or non-terminal output, so the path can be copied.
                console.print(f"{label} {escape(item.file_path)}", soft_wrap=True)
    for job in failed:
        reason = escape(str(job.error or job.error_code))
        err_console.print(f"[red]failed[/red] {escape(job.url)}: {reason}", soft_wrap=True)
    return len(failed)


async def run_get(request: CreateJobsRequest) -> int:
    """Download in-process (no HTTP). Returns the number of failed jobs."""
    paths = AppPaths.from_env()
    paths.ensure()
    db = Database(paths.db_file)
    store = SettingsStore(paths.settings_file, default_download_dir())
    manager = JobManager(db, store, make_router(), EventBus(), paths.thumbs_dir)
    await manager.start(resume=False)
    top_ids: list[str] = []
    try:
        top_ids = [job.id for job in await manager.create_jobs(request)]
        jobs = await _watch(manager, db, top_ids)
        return _summarize(db, jobs)
    finally:
        for job_id in top_ids:  # interrupted: do not leave work for the server to resume
            with contextlib.suppress(Exception):
                await manager.cancel(job_id)
        await manager.stop()
        db.close()


@app.command()
def get(
    urls: Annotated[list[str], typer.Argument(help="One or more links.")],
    preset: Annotated[
        Preset | None,
        typer.Option("--preset", help="Quality preset (default: your default preset in Settings)."),
    ] = None,
    max_height: Annotated[
        int | None, typer.Option("--max-height", help="Cap video height (e.g. 1080).")
    ] = None,
) -> None:
    """Download links without the web app (waits for playlists to finish)."""
    try:
        request = CreateJobsRequest(
            urls=urls, preset=preset, options=JobOptions(max_height=max_height)
        )
    except ValidationError as exc:
        for error in exc.errors():
            err_console.print(f"[red]Invalid input:[/red] {escape(str(error['msg']))}")
        raise typer.Exit(2) from exc
    try:
        failed = asyncio.run(run_get(request))
    except KeyboardInterrupt:
        err_console.print("Canceled.")
        raise typer.Exit(130) from None
    raise typer.Exit(1 if failed else 0)


# --------------------------------------------------------------------------- doctor / token


def _tool_row(table: Table, status: ToolStatus, *, required: bool) -> None:
    if status.found:
        table.add_row(
            status.name, "[green]OK[/green]", status.version or "", escape(status.path or "")
        )
        return
    style = "red" if required else "yellow"
    table.add_row(
        f"[{style}]{status.name}[/{style}]",
        f"[{style}]MISSING[/{style}]",
        "",
        escape(status.note or ""),
    )


def _doctor_table(info: SystemInfo) -> Table:
    table = Table(title=f"Downloady {info.version} on {info.platform} (Python {info.python})")
    for column in ("Component", "Status", "Version", "Path / note"):
        table.add_column(column)
    _tool_row(table, info.yt_dlp, required=True)
    _tool_row(table, info.ffmpeg, required=True)
    _tool_row(table, info.ffprobe, required=True)
    _tool_row(table, info.js_runtime, required=False)
    _tool_row(table, info.gallery_dl, required=False)
    writable = "[green]OK[/green]" if info.download_dir_writable else "[red]NOT WRITABLE[/red]"
    table.add_row("download folder", writable, "", escape(info.download_dir))
    table.add_row("show in folder", "yes" if info.can_reveal else "no", "", "")
    return table


def version_key(version: str) -> tuple[int, ...]:
    """``"2026.12.06"`` and ``"2026.12.6"`` compare equal (PyPI normalises the zeros)."""
    parts: list[int] = []
    for piece in version.split("."):
        digits = "".join(ch for ch in piece if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts)


def _doctor_hints(info: SystemInfo) -> list[str]:
    hints: list[str] = []
    if not info.ffmpeg.found or not info.ffprobe.found:
        hints.append("ffmpeg is required to merge best video + audio and to convert audio:")
        hints.extend(f"  {hint}" for hint in FFMPEG_HINTS)
    latest, current = info.latest_yt_dlp, info.yt_dlp.version
    if latest and current and version_key(latest) > version_key(current):
        hints.append(
            f"yt-dlp {latest} is available (you have {current}): "
            "uv tool upgrade downloady  (or: pip install -U yt-dlp)"
        )
    return hints


@app.command()
def doctor() -> None:
    """Check ffmpeg, yt-dlp, the JS runtime and the download folder."""
    paths = AppPaths.from_env()
    settings = SettingsStore(paths.settings_file, default_download_dir()).get()
    info = get_system_info(settings)
    console.print(_doctor_table(info))
    for hint in _doctor_hints(info):
        console.print(hint)
    healthy = info.ffmpeg.found and info.ffprobe.found and info.download_dir_writable
    raise typer.Exit(0 if healthy else 1)


@app.command()
def token() -> None:
    """Print the pairing token for the browser extension."""
    typer.echo(_load_token())


def main() -> None:
    app(prog_name="downloady")


if __name__ == "__main__":  # pragma: no cover
    main()
