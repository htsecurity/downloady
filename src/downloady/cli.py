"""``downloady`` command line: serve the app, download headless, diagnose, pair."""

from __future__ import annotations

import asyncio
import contextlib
import os
import threading
import time
import webbrowser
from collections.abc import Sequence
from types import FrameType
from typing import Annotated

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
from downloady.security import ENV_ALLOWED_HOSTS, load_or_create_token
from downloady.settings_store import SettingsStore
from downloady.system import get_system_info

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 9797
ALL_INTERFACES = frozenset({"0.0.0.0", "::", "[::]"})  # noqa: S104 (names we refuse by default)
POLL_SECONDS = 0.2
BROWSER_WAIT_SECONDS = 15.0
UNSAFE_FLAG = "--i-know-what-im-doing"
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


def browser_url(host: str, port: int) -> str:
    if host in ALL_INTERFACES:
        host = DEFAULT_HOST
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    return f"http://{host}:{port}/"


def check_bind(host: str, unsafe: bool) -> None:
    """Refuse to expose the API to the network unless explicitly configured."""
    if host not in ALL_INTERFACES:
        return
    if not os.environ.get(ENV_ALLOWED_HOSTS, "").strip() and not unsafe:
        err_console.print(
            f"[red]Refusing to bind {host}:[/red] this exposes the Downloady API to your "
            f"local network. Set {ENV_ALLOWED_HOSTS} to the host names you will use, or pass "
            f"{UNSAFE_FLAG}."
        )
        raise typer.Exit(2)
    err_console.print(
        f"[yellow]Warning:[/yellow] binding {host} exposes the API to your local network. "
        "Anyone who has the pairing token can download files to this machine."
    )


def server_is_running(url: str) -> bool:
    try:
        response = httpx.get(f"{url}api/health", timeout=1.0)
        return response.status_code == 200 and response.json().get("app") == "downloady"
    except (httpx.HTTPError, ValueError):
        return False


def _open_when_ready(url: str) -> None:
    deadline = time.monotonic() + BROWSER_WAIT_SECONDS
    while time.monotonic() < deadline:
        if server_is_running(url):
            webbrowser.open(url)
            return
        time.sleep(0.25)


class _Server(uvicorn.Server):
    """Ends open SSE streams as soon as Ctrl+C arrives, so shutdown is not held up by
    browsers that keep ``/api/events`` open (uvicorn waits for connections first)."""

    def __init__(self, config: uvicorn.Config, events: EventBus) -> None:
        super().__init__(config)
        self._events = events

    def handle_exit(self, sig: int, frame: FrameType | None) -> None:
        self._events.close()
        super().handle_exit(sig, frame)


def run_server(host: str, port: int) -> None:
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
    _Server(config, state.events).run()


def _serve(host: str, port: int, *, open_browser: bool, reuse: bool, unsafe: bool) -> None:
    check_bind(host, unsafe)
    url = browser_url(host, port)
    if reuse and server_is_running(url):
        console.print(f"Downloady is already running at [bold]{url}[/bold]")
        webbrowser.open(url)
        return
    console.print(f"Downloady {__version__} running at [bold]{url}[/bold]  (Ctrl+C to stop)")
    if open_browser:
        threading.Thread(target=_open_when_ready, args=(url,), daemon=True).start()
    run_server(host, port)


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
        host = os.environ.get("DOWNLOADY_HOST", DEFAULT_HOST)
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
                console.print(f"{label} {escape(item.file_path)}")
    for job in failed:
        reason = escape(str(job.error or job.error_code))
        err_console.print(f"[red]failed[/red] {escape(job.url)}: {reason}")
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
    paths = AppPaths.from_env()
    typer.echo(load_or_create_token(paths.token_file))


def main() -> None:
    app(prog_name="downloady")


if __name__ == "__main__":  # pragma: no cover
    main()
