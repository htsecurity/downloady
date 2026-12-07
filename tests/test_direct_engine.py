from __future__ import annotations

import functools
import http.server
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx

from downloady.engines import direct
from downloady.engines.base import DownloadContext, EngineError, JobCancelledError, ProgressUpdate
from downloady.engines.direct import DirectEngine, file_name, kind_for
from downloady.models import ErrorCode, JobOptions, JobPhase, MediaKind, Preset, Settings

URL = "https://files.example.org/pub/archive.zip"


def _settings(tmp_path: Path) -> Settings:
    return Settings(download_dir=str(tmp_path / "lib"))


def _ctx(
    tmp_path: Path, url: str = URL, updates: list[ProgressUpdate] | None = None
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
        cancel_event=threading.Event(),
    )


def _file(content_type: str, body: bytes = b"data", **headers: str) -> httpx.Response:
    return httpx.Response(200, headers={"content-type": content_type, **headers}, content=body)


# --------------------------------------------------------------------------- naming


@pytest.mark.parametrize(
    ("disposition", "url", "mime", "expected"),
    [
        ('attachment; filename="report.pdf"', URL, "application/pdf", "report.pdf"),
        (
            "attachment; filename*=UTF-8''Canci%C3%B3n%20n%C2%BA1.mp3",
            URL,
            "audio/mpeg",
            "Canción nº1.mp3",
        ),
        (None, "https://x.org/dl/my%20notes%3A%20v2.txt?x=1", "text/plain", "my notes - v2.txt"),
        (None, "https://x.org/download", "application/pdf", "download.pdf"),
        (None, "https://x.org/", "application/octet-stream", "download"),
        (None, "https://x.org/..", "application/zip", "download.zip"),
        ('attachment; filename="../../etc/passwd"', URL, "text/plain", "..-..-etc-passwd"),
    ],
)  # fmt: skip
def test_file_name(disposition: str | None, url: str, mime: str, expected: str) -> None:
    assert file_name(disposition, url, mime) == expected


@pytest.mark.parametrize(
    ("mime", "name", "kind"),
    [
        ("video/mp4", "a.bin", MediaKind.VIDEO),
        ("audio/flac", "a", MediaKind.AUDIO),
        ("image/png", "a", MediaKind.IMAGE),
        ("application/zip", "a.zip", MediaKind.FILE),
        ("application/octet-stream", "clip.mp4", MediaKind.VIDEO),
        ("", "song.mp3", MediaKind.AUDIO),
        ("application/octet-stream", "blob", MediaKind.FILE),
    ],
)
def test_kind_for(mime: str, name: str, kind: MediaKind) -> None:
    assert kind_for(mime, name) is kind


# --------------------------------------------------------------------------- inspect


@respx.mock
def test_inspect_uses_head(tmp_path: Path) -> None:
    respx.head(URL).mock(return_value=_file("application/zip", **{"content-length": "2048"}))

    result = DirectEngine().inspect(URL, _settings(tmp_path))

    assert result.engine == "direct"
    assert result.platform == "direct"
    assert result.platform_name == "files.example.org"
    assert result.kind is MediaKind.FILE
    assert result.title == "archive.zip"
    assert result.uploader == "files.example.org"
    assert result.suggested_preset is Preset.AUTO


@respx.mock
def test_probe_reports_size_and_final_url_after_redirect() -> None:
    final = "https://cdn.example.org/real/video.mp4"
    respx.head(URL).mock(return_value=httpx.Response(302, headers={"location": final}))
    respx.head(final).mock(return_value=_file("video/mp4", b"x" * 10))

    remote = DirectEngine().probe(URL)

    assert remote.url == final
    assert remote.name == "video.mp4"
    assert remote.size == 10
    assert remote.kind is MediaKind.VIDEO


@pytest.mark.parametrize("head", [httpx.Response(405), httpx.Response(200)])
@respx.mock
def test_probe_falls_back_to_get(head: httpx.Response) -> None:
    respx.head(URL).mock(return_value=head)
    get = respx.get(URL).mock(return_value=_file("application/zip"))

    remote = DirectEngine().probe(URL)

    assert get.called
    assert remote.mime == "application/zip"


@pytest.mark.parametrize(
    ("response", "code"),
    [
        (_file("text/html; charset=utf-8", b"<html>"), ErrorCode.UNSUPPORTED_URL),
        (_file("application/xhtml+xml"), ErrorCode.UNSUPPORTED_URL),
        (httpx.Response(404), ErrorCode.UNAVAILABLE),
        (httpx.Response(410), ErrorCode.UNAVAILABLE),
        (httpx.Response(403), ErrorCode.LOGIN_REQUIRED),
        (httpx.Response(429), ErrorCode.RATE_LIMITED),
        (httpx.Response(500), ErrorCode.NETWORK),
    ],
)
@respx.mock
def test_inspect_rejects_pages_and_http_errors(
    tmp_path: Path, response: httpx.Response, code: ErrorCode
) -> None:
    respx.head(URL).mock(return_value=response)
    respx.get(URL).mock(return_value=response)

    with pytest.raises(EngineError) as info:
        DirectEngine().inspect(URL, _settings(tmp_path))

    assert info.value.code is code


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (httpx.ConnectError("refused"), ErrorCode.NETWORK),
        (httpx.ReadTimeout("slow"), ErrorCode.NETWORK),
        (httpx.UnsupportedProtocol("ftp"), ErrorCode.INVALID_URL),
    ],
)
@respx.mock
def test_inspect_maps_transport_errors(tmp_path: Path, error: Exception, code: ErrorCode) -> None:
    respx.head(URL).mock(side_effect=error)

    with pytest.raises(EngineError) as info:
        DirectEngine().inspect(URL, _settings(tmp_path))

    assert info.value.code is code


def test_compressed_responses_have_no_trusted_size() -> None:
    request = httpx.Request("GET", URL)
    response = httpx.Response(
        200,
        headers={"content-type": "text/plain", "content-encoding": "gzip", "content-length": "5"},
        request=request,
    )
    assert direct.remote_file(response).size is None


# --------------------------------------------------------------------------- download


@respx.mock
def test_download_streams_into_files_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Arrange
    monkeypatch.setattr(direct, "REPORT_INTERVAL", 0.0)
    body = b"z" * (direct.CHUNK_SIZE * 2 + 10)
    respx.get(URL).mock(return_value=_file("application/zip", body))
    updates: list[ProgressUpdate] = []

    # Act
    items = DirectEngine().download(_ctx(tmp_path, updates=updates))

    # Assert
    path = Path(items[0].file_path)
    assert path == (tmp_path / "lib/Files/archive.zip").resolve()
    assert path.read_bytes() == body
    assert not path.with_name("archive.zip.part").exists()
    item = items[0]
    assert (item.kind, item.platform, item.title) == (MediaKind.FILE, "direct", "archive")
    assert item.source_url == URL
    assert item.uploader == "files.example.org"
    downloading = [u for u in updates if u.phase is JobPhase.DOWNLOADING and u.total_bytes]
    assert downloading and downloading[-1].total_bytes == len(body)
    assert all(u.progress is None or 0 <= u.progress < 1 for u in downloading)
    assert updates[-1] == ProgressUpdate(phase=JobPhase.DONE, progress=1.0)


@pytest.mark.parametrize(
    ("url", "mime", "folder"),
    [
        ("https://cdn.example.org/v/clip.mp4", "video/mp4", "Videos/direct/cdn.example.org"),
        ("https://cdn.example.org/a/tone.flac", "audio/flac", "Audio/direct/cdn.example.org"),
        ("https://cdn.example.org/i/pic.png", "image/png", "Images/direct/cdn.example.org"),
    ],
)
@respx.mock
def test_download_organises_media_by_kind(tmp_path: Path, url: str, mime: str, folder: str) -> None:
    respx.get(url).mock(return_value=_file(mime))

    items = DirectEngine().download(_ctx(tmp_path, url=url))

    path = Path(items[0].file_path)
    assert path.parent == (tmp_path / "lib" / folder).resolve()
    assert path.name == url.rsplit("/", 1)[1]


@respx.mock
def test_download_never_overwrites(tmp_path: Path) -> None:
    folder = tmp_path / "lib/Files"
    folder.mkdir(parents=True)
    (folder / "archive.zip").write_bytes(b"old")
    respx.get(URL).mock(return_value=_file("application/zip", b"new"))

    items = DirectEngine().download(_ctx(tmp_path))

    assert Path(items[0].file_path).name == "archive (2).zip"
    assert (folder / "archive.zip").read_bytes() == b"old"


@respx.mock
def test_download_cancel_removes_the_part_file(tmp_path: Path) -> None:
    ctx = _ctx(tmp_path)

    def body() -> Iterator[bytes]:
        yield b"a" * 1000
        ctx.cancel_event.set()
        yield b"b" * 1000

    respx.get(URL).mock(
        return_value=httpx.Response(
            200, headers={"content-type": "application/zip"}, content=body()
        )
    )

    with pytest.raises(JobCancelledError):
        DirectEngine().download(ctx)

    assert list((tmp_path / "lib/Files").iterdir()) == []


@respx.mock
def test_download_refuses_html(tmp_path: Path) -> None:
    respx.get(URL).mock(return_value=_file("text/html", b"<html>"))

    with pytest.raises(EngineError) as info:
        DirectEngine().download(_ctx(tmp_path))

    assert info.value.code is ErrorCode.UNSUPPORTED_URL
    assert not (tmp_path / "lib").exists()


class _ShortHandler(http.server.BaseHTTPRequestHandler):
    """Announces 100 bytes and sends 10 (a dropped connection)."""

    def do_GET(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "application/zip")
        self.send_header("Content-Length", "100")
        self.end_headers()
        self.wfile.write(b"x" * 10)

    def log_message(self, format: str, *args: Any) -> None:
        return None


class _QuietFiles(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        return None


def _serve(handler: Any) -> tuple[http.server.ThreadingHTTPServer, str]:
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"


def test_download_incomplete_body_fails_without_leftovers(tmp_path: Path) -> None:
    server, base = _serve(_ShortHandler)
    try:
        with pytest.raises(EngineError) as info:
            DirectEngine().download(_ctx(tmp_path, url=f"{base}/file.zip"))
    finally:
        server.shutdown()
        server.server_close()

    assert info.value.code is ErrorCode.NETWORK
    assert [p for p in (tmp_path / "lib").rglob("*") if p.is_file()] == []


def test_download_from_a_real_local_server(tmp_path: Path) -> None:
    # Arrange: a real HTTP server, no mocks.
    served = tmp_path / "served"
    served.mkdir()
    payload = bytes(range(256)) * 4096  # 1 MiB
    (served / "data set.bin").write_bytes(payload)
    server, base = _serve(functools.partial(_QuietFiles, directory=str(served)))

    # Act
    try:
        engine = DirectEngine()
        inspected = engine.inspect(f"{base}/data%20set.bin", _settings(tmp_path))
        items = engine.download(_ctx(tmp_path, url=f"{base}/data%20set.bin"))
    finally:
        server.shutdown()
        server.server_close()

    # Assert
    assert inspected.title == "data set.bin"
    assert inspected.kind is MediaKind.FILE
    path = Path(items[0].file_path)
    assert path.name == "data set.bin"
    assert path.read_bytes() == payload
