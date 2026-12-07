"""Shared fixtures.

Autouse fixtures here only redirect Downloady's storage to ``tmp_path`` and keep tests
off the network / desktop (browser, PyPI). They are safe for every test module. Fakes
(engines, router) are plain classes that tests opt into.
"""

from __future__ import annotations

import hashlib
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

import pytest

from downloady.engines.base import DownloadContext, EngineError, ProgressUpdate
from downloady.models import (
    EntryMeta,
    ErrorCode,
    InspectResult,
    JobPhase,
    MediaKind,
    NewLibraryItem,
    Settings,
)
from downloady.sources import detect_platform

if TYPE_CHECKING:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

_ENV_TO_CLEAR = (
    "DOWNLOADY_TOKEN",
    "DOWNLOADY_ALLOWED_HOSTS",
    "DOWNLOADY_NO_REVEAL",
    "DOWNLOADY_HOST",
    "DOWNLOADY_PORT",
)


@dataclass(frozen=True)
class Dirs:
    config: Path
    data: Path
    downloads: Path


@pytest.fixture(autouse=True)
def downloady_dirs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Dirs:
    """Every test gets private config/data/download dirs (never the real home)."""
    dirs = Dirs(tmp_path / "config", tmp_path / "data", tmp_path / "downloads")
    monkeypatch.setenv("DOWNLOADY_CONFIG_DIR", str(dirs.config))
    monkeypatch.setenv("DOWNLOADY_DATA_DIR", str(dirs.data))
    monkeypatch.setenv("DOWNLOADY_DOWNLOAD_DIR", str(dirs.downloads))
    for name in _ENV_TO_CLEAR:
        monkeypatch.delenv(name, raising=False)
    return dirs


@pytest.fixture(autouse=True)
def _fresh_path_claims(monkeypatch: pytest.MonkeyPatch) -> None:
    """Engines called directly (no job manager) never release their name claims."""
    monkeypatch.setattr("downloady.organizer._claims", {})


@pytest.fixture(autouse=True)
def _no_desktop_or_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """No browser windows and no PyPI calls from the server/CLI code under test."""
    monkeypatch.setattr("webbrowser.open", lambda *_a, **_k: True)
    monkeypatch.setattr("downloady.system.fetch_latest_yt_dlp", lambda: None)
    from downloady.system import clear_latest_cache

    clear_latest_cache()


# --------------------------------------------------------------------------- fakes

FAKE_ENGINE = "fake"


def media_id_for(url: str) -> str:
    return hashlib.sha1(url.encode(), usedforsecurity=False).hexdigest()[:11]


@dataclass
class FakeEngine:
    """Behaviour is chosen by the URL path's first segment:

    ``/ok/...`` writes a small file; ``/fail/<error_code>/...`` raises EngineError;
    ``/crash/...`` raises RuntimeError; ``/block/...`` reports progress until canceled;
    ``/slow/...`` sleeps ``slow_seconds`` then succeeds; ``/empty/...`` returns [].
    URLs in ``fail_first`` fail once with ``network`` (a ``/slow/`` one after its sleep).
    """

    name: str = FAKE_ENGINE
    slow_seconds: float = 0.2
    kind: MediaKind = MediaKind.VIDEO
    calls: list[str] = field(default_factory=list)
    active: int = 0
    max_active: int = 0
    lock: threading.Lock = field(default_factory=threading.Lock)
    started: threading.Event = field(default_factory=threading.Event)
    fail_first: set[str] = field(default_factory=set)  # these URLs fail once (network)
    contexts: list[DownloadContext] = field(default_factory=list)

    def inspect(self, url: str, settings: Settings) -> InspectResult:
        raise NotImplementedError

    def download(self, ctx: DownloadContext) -> list[NewLibraryItem]:
        with self.lock:
            self.calls.append(ctx.url)
            self.contexts.append(ctx)
            self.active += 1
            self.max_active = max(self.max_active, self.active)
        self.started.set()
        try:
            return self._behave(ctx)
        finally:
            with self.lock:
                self.active -= 1

    def _behave(self, ctx: DownloadContext) -> list[NewLibraryItem]:
        parts = [p for p in urlsplit(ctx.url).path.split("/") if p]
        action = parts[0] if parts else "ok"
        ctx.report(ProgressUpdate(phase=JobPhase.DOWNLOADING, progress=0.1))
        with self.lock:
            fail_now = ctx.url in self.fail_first
            self.fail_first.discard(ctx.url)
        if fail_now:
            if action == "slow":  # hold the media for a while before failing
                time.sleep(self.slow_seconds)
            raise EngineError(ErrorCode.NETWORK, "fake transient failure")
        if action == "fail":
            raise EngineError(ErrorCode(parts[1]), f"fake failure {parts[1]}")
        if action == "crash":
            raise RuntimeError("boom")
        if action == "empty":
            return []
        if action == "block":
            self._block(ctx)
        if action == "slow":
            time.sleep(self.slow_seconds)
        return [self._write(ctx)]

    @staticmethod
    def _block(ctx: DownloadContext, limit: float = 10.0) -> None:
        deadline = time.monotonic() + limit
        step = 0
        while time.monotonic() < deadline:
            ctx.check_cancelled()
            step += 1
            ctx.report(ProgressUpdate(progress=min(0.99, step / 1000), speed=1000.0))
            time.sleep(0.005)
        raise AssertionError("blocked download was never canceled")

    def _write(self, ctx: DownloadContext) -> NewLibraryItem:
        title = (
            ctx.entry.title if ctx.entry and ctx.entry.title else f"Clip {media_id_for(ctx.url)}"
        )
        root = Path(ctx.settings.download_dir)
        root.mkdir(parents=True, exist_ok=True)
        path = root / f"{media_id_for(ctx.url)}.mp4"
        path.write_bytes(b"\x00" * 1024)
        ctx.report(ProgressUpdate(phase=JobPhase.PROCESSING, progress=1.0))
        platform, _name = detect_platform(ctx.url)
        media_id = ctx.entry.media_id if ctx.entry and ctx.entry.media_id else media_id_for(ctx.url)
        return NewLibraryItem(
            kind=self.kind,
            file_path=str(path),
            title=title,
            platform=platform,
            source_url=ctx.url,
            media_id=media_id,
            artist=ctx.entry.artist if ctx.entry else "Synthetic Artist",
        )


@dataclass
class FakeRouter:
    """Single items by default; URLs registered in ``collections`` expand into entries."""

    engine: FakeEngine = field(default_factory=FakeEngine)
    collections: dict[str, list[str]] = field(default_factory=dict)
    collection_kind: MediaKind = MediaKind.VIDEO
    inspect_error: dict[str, ErrorCode] = field(default_factory=dict)
    inspect_calls: list[str] = field(default_factory=list)

    def inspect(self, url: str, settings: Settings) -> InspectResult:
        self.inspect_calls.append(url)
        if url in self.inspect_error:
            raise EngineError(self.inspect_error[url], "fake inspect failure")
        platform, name = detect_platform(url)
        if url in self.collections:
            entries = [
                EntryMeta(url=u, media_id=media_id_for(u), title=f"Track {i + 1}", artist="Synth")
                for i, u in enumerate(self.collections[url])
            ]
            return InspectResult(
                url=url,
                platform=platform,
                platform_name=name,
                engine=self.engine.name,
                kind=self.collection_kind,
                is_collection=True,
                collection_type="playlist",
                title="Synthetic Playlist",
                entries=entries,
                entry_count=len(entries),
            )
        return InspectResult(
            url=url,
            platform=platform,
            platform_name=name,
            engine=self.engine.name,
            kind=self.engine.kind,
            media_id=media_id_for(url),
            title=f"Clip {media_id_for(url)}",
        )

    def get(self, name: str) -> FakeEngine:
        if name != self.engine.name:
            raise KeyError(name)
        return self.engine


@pytest.fixture
def fake_router() -> FakeRouter:
    return FakeRouter()


def wait_until(predicate: Callable[[], bool], timeout: float = 5.0) -> None:
    """Synchronous polling helper (for TestClient based tests)."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.01)
    raise AssertionError("condition not met in time")


@pytest.fixture
def no_trash(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[str]]:
    """Record send2trash calls instead of touching the real OS trash."""
    trashed: list[str] = []

    def fake(path: str) -> None:
        trashed.append(path)
        Path(path).unlink()

    monkeypatch.setattr("downloady.api.routes_library.send2trash", fake)
    yield trashed


# --------------------------------------------------------------------------- API

BASE_URL = "http://127.0.0.1:9797"
TEST_TOKEN = "test-token-0123456789"


@dataclass
class Api:
    client: TestClient
    app: FastAPI
    router: FakeRouter
    token: str

    @property
    def auth(self) -> dict[str, str]:
        return {"X-Downloady-Token": self.token}


@pytest.fixture
def static_dir(tmp_path: Path) -> Path:
    folder = tmp_path / "static"
    folder.mkdir()
    return folder


@pytest.fixture
def api(
    monkeypatch: pytest.MonkeyPatch, fake_router: FakeRouter, static_dir: Path
) -> Iterator[Api]:
    """A running app (lifespan started) with a fake router and a fixed token."""
    from fastapi.testclient import TestClient

    from downloady.api.app import create_app

    monkeypatch.setenv("DOWNLOADY_TOKEN", TEST_TOKEN)
    app = create_app(router=fake_router, static_dir=static_dir, sse_ping_interval=0.2)
    with TestClient(app, base_url=BASE_URL) as client:
        yield Api(client=client, app=app, router=fake_router, token=TEST_TOKEN)
