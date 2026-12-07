from __future__ import annotations

import functools
import http.server
import json
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path
from typing import Any

import pytest

from downloady.engines.base import DownloadContext, EngineError, JobCancelledError, ProgressUpdate
from downloady.engines.gallery import (
    INSPECT_LIMIT,
    GalleryEngine,
    RunResult,
    base_command,
    downloaded_files,
    gallery_meta,
    run_process,
)
from downloady.models import ErrorCode, JobOptions, JobPhase, MediaKind, Preset, Settings

POST = "https://www.instagram.com/p/SyntheticPost1/"


def _settings(tmp_path: Path, **overrides: Any) -> Settings:
    return Settings(download_dir=str(tmp_path / "lib"), **overrides)


def _ctx(
    tmp_path: Path,
    url: str = POST,
    updates: list[ProgressUpdate] | None = None,
    cancel: threading.Event | None = None,
) -> DownloadContext:
    sink: list[ProgressUpdate] = updates if updates is not None else []
    return DownloadContext(
        job_id="job-1",
        url=url,
        preset=Preset.AUTO,
        options=JobOptions(),
        settings=_settings(tmp_path),
        thumbs_dir=tmp_path / "thumbs",
        report=sink.append,
        cancel_event=cancel or threading.Event(),
    )


def _post_messages(count: int = 2, *, declared: int | None = None) -> list[Any]:
    """Shaped like ``gallery-dl -j`` output for a post (synthetic values)."""
    base = {
        "category": "instagram",
        "subcategory": "post",
        "post_id": "3141592653",
        "description": "A synthetic caption\nsecond line",
        "username": "synthetic.user",
    }
    if declared is not None:
        base["count"] = declared
    messages: list[Any] = [[2, base]]
    messages += [
        [3, f"https://cdn.invalid/{i}.jpg", {**base, "num": i + 1, "extension": "jpg"}]
        for i in range(count)
    ]
    return messages


class FakeRunner:
    """Replaces the gallery-dl subprocess: answers ``-j`` and simulates downloads."""

    def __init__(self, messages: list[Any], files: Sequence[str] = ("a.jpg", "b.mp4")) -> None:
        self.messages = messages
        self.files = list(files)
        self.calls: list[list[str]] = []
        self.returncode = 0
        self.stderr: list[str] = []
        self.extra_lines: list[str] = []
        self.on_download: Callable[[Path], None] | None = None

    def __call__(
        self,
        argv: Sequence[str],
        timeout: float,
        cancel_event: threading.Event | None,
        on_line: Callable[[str], None] | None,
    ) -> RunResult:
        args = list(argv)
        self.calls.append(args)
        if "-j" in args:
            return RunResult(0, json.dumps(self.messages).splitlines(), self.stderr)
        folder = Path(args[args.index("-D") + 1])
        lines: list[str] = []
        for name in self.files:
            path = folder / name
            path.write_bytes(b"img")
            lines.append(str(path))
            if on_line is not None:
                on_line(str(path))
            if self.on_download is not None:
                self.on_download(folder)
        lines += self.extra_lines
        return RunResult(self.returncode, lines, self.stderr)


def _engine(runner: FakeRunner, supported: bool = True) -> GalleryEngine:
    return GalleryEngine(runner=runner, finder=lambda url: supported)


# --------------------------------------------------------------------------- support


def test_supports_uses_gallery_dl_extractors() -> None:
    engine = GalleryEngine()

    assert engine.supports(POST) is True
    assert engine.supports("https://example.com/article") is False


def test_plain_file_links_are_left_to_the_direct_engine() -> None:
    """gallery-dl's catch-all "directlink" extractor matches any URL ending in a file
    extension (PDF, ZIP…); the direct engine classifies and stores those correctly."""
    engine = GalleryEngine()

    assert engine.supports("https://files.example/docs/report.pdf") is False
    assert engine.supports("https://files.example/pics/photo.jpg") is False


def test_supports_can_be_injected() -> None:
    assert GalleryEngine(finder=lambda url: url.endswith("x")).supports("https://a/x") is True


def test_base_command_runs_gallery_dl_without_user_config(tmp_path: Path) -> None:
    argv = base_command(_settings(tmp_path))

    assert argv[:3] == [sys.executable, "-m", "gallery_dl"]
    assert "--config-ignore" in argv
    assert "output.mode=pipe" in argv
    assert "--cookies-from-browser" not in argv


def test_base_command_passes_browser_cookies(tmp_path: Path) -> None:
    argv = base_command(_settings(tmp_path, cookies_from_browser="firefox"))

    assert argv[-2:] == ["--cookies-from-browser", "firefox"]


# --------------------------------------------------------------------------- inspect


def test_inspect_reads_gallery_metadata(tmp_path: Path) -> None:
    runner = FakeRunner(_post_messages(3))

    result = _engine(runner).inspect(POST, _settings(tmp_path))

    assert result.engine == "gallery"
    assert result.kind is MediaKind.IMAGE
    assert result.is_collection is False
    assert result.platform == "instagram"
    assert result.title == "A synthetic caption"
    assert result.uploader == "synthetic.user"
    assert result.media_id == "3141592653"
    assert result.entry_count == 3
    assert result.thumbnail == "https://cdn.invalid/0.jpg"
    assert runner.calls[0][-4:] == ["--range", f"1-{INSPECT_LIMIT}", "-j", POST]


def test_inspect_prefers_declared_count(tmp_path: Path) -> None:
    runner = FakeRunner(_post_messages(1, declared=12))

    result = _engine(runner).inspect(POST, _settings(tmp_path))

    assert result.entry_count == 12


def test_inspect_unknown_site_uses_gallery_dl_category(tmp_path: Path) -> None:
    url = "https://pics.example.net/album/7"
    messages = [[3, "https://pics.example.net/1.png", {"category": "Booru", "title": "T"}]]

    result = _engine(FakeRunner(messages)).inspect(url, _settings(tmp_path))

    assert result.platform == "booru"


def test_gallery_meta_count_is_unknown_when_listing_hits_the_limit() -> None:
    meta = gallery_meta(_post_messages(5), limit=5)
    assert meta.count is None


def test_gallery_meta_reads_nested_people_and_queues() -> None:
    messages = [[6, "https://x.invalid/post/1", {"author": {"name": "Nested Name"}, "id": 9}]]

    meta = gallery_meta(messages, limit=10)

    assert meta.uploader == "Nested Name"
    assert meta.media_id == "9"
    assert meta.count == 1
    assert meta.thumbnail is None


@pytest.mark.parametrize(
    ("payload", "code"),
    [
        ({"error": "NotFoundError", "message": "Post not found"}, ErrorCode.UNAVAILABLE),
        ({"error": "AuthorizationError", "message": "login required"}, ErrorCode.LOGIN_REQUIRED),
        ({"error": "HttpError", "message": "429 Too Many Requests"}, ErrorCode.RATE_LIMITED),
        ({"error": "Weird", "message": "something odd"}, ErrorCode.UNKNOWN),
        ("not a dict", ErrorCode.UNKNOWN),
    ],
)  # fmt: skip
def test_inspect_maps_gallery_dl_errors(tmp_path: Path, payload: Any, code: ErrorCode) -> None:
    runner = FakeRunner([[-1, payload]])

    with pytest.raises(EngineError) as info:
        _engine(runner).inspect(POST, _settings(tmp_path))

    assert info.value.code is code


def test_inspect_with_no_output_uses_stderr(tmp_path: Path) -> None:
    runner = FakeRunner([])
    runner.stderr = ["[gallery-dl][error] Unsupported URL 'https://example.com/x'"]

    with pytest.raises(EngineError) as info:
        _engine(runner).inspect(POST, _settings(tmp_path))

    assert info.value.code is ErrorCode.UNSUPPORTED_URL


def test_inspect_with_nothing_at_all_is_unavailable(tmp_path: Path) -> None:
    with pytest.raises(EngineError) as info:
        _engine(FakeRunner([])).inspect(POST, _settings(tmp_path))

    assert info.value.code is ErrorCode.UNAVAILABLE


def test_inspect_with_garbage_output_fails(tmp_path: Path) -> None:
    class Garbage(FakeRunner):
        def __call__(self, *args: Any) -> RunResult:
            return RunResult(1, ["not json"], ["[instagram][error] HTTP Error 429"])

    with pytest.raises(EngineError) as info:
        _engine(Garbage([])).inspect(POST, _settings(tmp_path))

    assert info.value.code is ErrorCode.RATE_LIMITED


# --------------------------------------------------------------------------- download


def test_download_writes_into_the_image_folder(tmp_path: Path) -> None:
    # Arrange: gallery-dl declares the post's file count.
    runner = FakeRunner(_post_messages(2, declared=2))
    updates: list[ProgressUpdate] = []

    # Act
    items = _engine(runner).download(_ctx(tmp_path, updates=updates))

    # Assert
    folder = (tmp_path / "lib/Images/instagram/synthetic.user").resolve()
    assert [Path(i.file_path) for i in items] == [folder / "a.jpg", folder / "b.mp4"]
    assert [i.kind for i in items] == [MediaKind.IMAGE, MediaKind.VIDEO]
    assert [i.title for i in items] == ["A synthetic caption (1/2)", "A synthetic caption (2/2)"]
    assert [i.media_id for i in items] == ["3141592653:1", "3141592653:2"]
    assert all(i.platform == "instagram" and i.uploader == "synthetic.user" for i in items)
    download_call = runner.calls[1]
    assert download_call[-3:] == ["-D", str(folder), POST]
    assert runner.calls[0][-4:-2] == ["--range", "1-1"]
    fractions = [u.progress for u in updates if u.phase is JobPhase.DOWNLOADING and u.progress]
    assert fractions == [pytest.approx(0.5), pytest.approx(0.999)]
    assert updates[-1] == ProgressUpdate(phase=JobPhase.DONE, progress=1.0)


def test_download_single_file_keeps_plain_title(tmp_path: Path) -> None:
    runner = FakeRunner(_post_messages(1), files=["only.png"])

    items = _engine(runner).download(_ctx(tmp_path))

    assert items[0].title == "A synthetic caption"
    assert items[0].media_id == "3141592653"


def test_download_progress_without_known_total_keeps_moving(tmp_path: Path) -> None:
    runner = FakeRunner(_post_messages(INSPECT_LIMIT), files=["1.jpg", "2.jpg", "3.jpg"])
    updates: list[ProgressUpdate] = []

    _engine(runner).download(_ctx(tmp_path, updates=updates))

    fractions = [u.progress for u in updates if u.phase is JobPhase.DOWNLOADING and u.progress]
    assert fractions == sorted(fractions) and all(f < 1 for f in fractions if f is not None)


def test_download_partial_failure_still_returns_files(tmp_path: Path) -> None:
    runner = FakeRunner(_post_messages(2))
    runner.returncode = 4

    items = _engine(runner).download(_ctx(tmp_path))

    assert len(items) == 2


def test_download_without_files_raises_the_gallery_dl_error(tmp_path: Path) -> None:
    runner = FakeRunner(_post_messages(2), files=[])
    runner.stderr = ["[instagram][error] HttpError: '401 Unauthorized' (login required)"]

    with pytest.raises(EngineError) as info:
        _engine(runner).download(_ctx(tmp_path))

    assert info.value.code is ErrorCode.LOGIN_REQUIRED


def _part_dir(argv: Sequence[str]) -> Path:
    options = [argv[i + 1] for i, arg in enumerate(argv[:-1]) if arg == "-o"]
    [value] = [o.split("=", 1)[1] for o in options if o.startswith("part-directory=")]
    return Path(value)


def test_download_writes_partials_into_a_private_folder(tmp_path: Path) -> None:
    # Arrange
    runner = FakeRunner(_post_messages(2))
    seen: list[bool] = []
    runner.on_download = lambda folder: seen.append(_part_dir(runner.calls[-1]).is_dir())

    # Act
    _engine(runner).download(_ctx(tmp_path))

    # Assert: one folder per job, inside the library, gone once the job ends.
    part_dir = _part_dir(runner.calls[1])
    assert "job-1" in part_dir.name
    assert part_dir.is_relative_to((tmp_path / "lib").resolve())
    assert seen and all(seen)
    assert not part_dir.exists()
    assert runner.calls[1][-3:] == [
        "-D",
        str((tmp_path / "lib/Images/instagram/synthetic.user").resolve()),
        POST,
    ]


def test_download_cancel_removes_only_this_runs_files(tmp_path: Path) -> None:
    # Arrange: an older file, plus a finished file and a .part of another job that
    # downloads into the same folder (same uploader) while this one runs.
    folder = tmp_path / "lib/Images/instagram/synthetic.user"
    folder.mkdir(parents=True)
    (folder / "older.jpg").write_bytes(b"keep")
    runner = FakeRunner(_post_messages(2))

    def cancel_after_first(where: Path) -> None:
        (where / "other-job.jpg").write_bytes(b"foreign")
        (where / "c.jpg.part").write_bytes(b"foreign partial")
        (_part_dir(runner.calls[-1]) / "d.jpg.part").write_bytes(b"our partial")
        raise JobCancelledError

    runner.on_download = cancel_after_first

    # Act
    with pytest.raises(JobCancelledError):
        _engine(runner).download(_ctx(tmp_path))

    # Assert: a.jpg and our partial are gone; the other job's files stay.
    assert sorted(p.name for p in folder.iterdir()) == ["c.jpg.part", "older.jpg", "other-job.jpg"]
    assert not _part_dir(runner.calls[-1]).exists()


def test_download_metadata_pass_honours_cancel(tmp_path: Path) -> None:
    seen: list[threading.Event | None] = []

    class Recording(FakeRunner):
        def __call__(
            self,
            argv: Sequence[str],
            timeout: float,
            cancel_event: threading.Event | None,
            on_line: Callable[[str], None] | None,
        ) -> RunResult:
            seen.append(cancel_event)
            return super().__call__(argv, timeout, cancel_event, on_line)

    ctx = _ctx(tmp_path)
    _engine(Recording(_post_messages(1), files=["x.jpg"])).download(ctx)

    assert seen == [ctx.cancel_event, ctx.cancel_event]


def test_downloaded_files_reports_new_files_inside_the_folder(tmp_path: Path) -> None:
    folder = tmp_path / "f"
    folder.mkdir()
    new, old, outside = folder / "new.jpg", folder / "old.jpg", tmp_path / "outside.jpg"
    for path in (new, old, outside):
        path.write_bytes(b"x")
    lines = [str(new), f"# {old}", str(outside), "", str(folder / "missing.jpg"), str(new)]

    assert downloaded_files(lines, folder) == [new.resolve()]
    assert downloaded_files([f"# {old}"], folder) == [old.resolve()]


# --------------------------------------------------------------------------- real processes


def _python(code: str) -> list[str]:
    return [sys.executable, "-c", code]


def test_run_process_streams_lines() -> None:
    seen: list[str] = []

    result = run_process(
        _python("import sys; print('one'); print('two'); sys.stderr.write('warn\\n'); sys.exit(3)"),
        10.0,
        None,
        seen.append,
    )

    assert seen == ["one", "two"]
    assert result == RunResult(returncode=3, stdout=["one", "two"], stderr=["warn"])


def test_run_process_cancel_kills_the_process() -> None:
    cancel = threading.Event()
    code = "import time; print('start', flush=True); time.sleep(30)"
    started = time.monotonic()

    with pytest.raises(JobCancelledError):
        run_process(_python(code), 60.0, cancel, lambda line: cancel.set())

    assert time.monotonic() - started < 10


def test_run_process_timeout() -> None:
    with pytest.raises(EngineError) as info:
        run_process(_python("import time; time.sleep(30)"), 0.5, None, None)

    assert info.value.code is ErrorCode.NETWORK


def test_run_process_survives_a_failing_callback() -> None:
    def explode(line: str) -> None:
        raise RuntimeError("callback bug")

    result = run_process(_python("print('x')"), 10.0, None, explode)

    assert result.stdout == ["x"]


def test_real_gallery_dl_rejects_unsupported_urls(tmp_path: Path) -> None:
    with pytest.raises(EngineError) as info:
        GalleryEngine().inspect("https://example.com/nothing-here", _settings(tmp_path))

    assert info.value.code is ErrorCode.UNSUPPORTED_URL


class _Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        return None


@pytest.fixture
def image_server(tmp_path: Path) -> Iterator[str]:
    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg not installed")
    served = tmp_path / "served"
    served.mkdir()
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=green:s=32x32",
         "-frames:v", "1", str(served / "pic.png")],
        check=True,
    )  # fmt: skip
    handler = functools.partial(_Quiet, directory=str(served))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def test_real_gallery_dl_downloads_a_direct_image(tmp_path: Path, image_server: str) -> None:
    """End to end with the real gallery-dl subprocess (its ``directlink`` extractor)."""
    url = f"{image_server}/pic.png"
    engine = GalleryEngine()

    inspected = engine.inspect(url, _settings(tmp_path))
    items = engine.download(_ctx(tmp_path, url=url))

    assert inspected.kind is MediaKind.IMAGE
    assert inspected.entry_count == 1
    assert len(items) == 1
    path = Path(items[0].file_path)
    assert path.is_file() and path.suffix == ".png"
    assert path.is_relative_to((tmp_path / "lib/Images").resolve())
    assert items[0].kind is MediaKind.IMAGE
    assert not (tmp_path / "lib/.downloady-parts").exists()
