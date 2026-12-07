from __future__ import annotations

import asyncio
import contextlib
import json
import threading
import time
from collections.abc import AsyncIterator, Callable, Coroutine
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar
from urllib.parse import urlsplit

import pytest

from downloady import db as db_module
from downloady.db import FILE_FAMILY, IMAGE_FAMILY, Database, LibraryQuery
from downloady.engines.base import DownloadContext, EngineError
from downloady.events import EventBus, Subscription
from downloady.jobs import (
    PROGRESS_INTERVAL,
    JobConflictError,
    JobManager,
    JobNotFoundError,
    _same_media,
    dedupe_family,
)
from downloady.models import (
    CreateJobsRequest,
    EntryMeta,
    ErrorCode,
    Job,
    JobOptions,
    JobPhase,
    JobStatus,
    LibraryItem,
    MediaKind,
    NewLibraryItem,
    Preset,
)
from downloady.organizer import claim_path
from downloady.paths import AppPaths, default_download_dir
from downloady.settings_store import SettingsStore
from downloady.sources import detect_platform
from tests.conftest import FakeEngine, FakeRouter, media_id_for

if TYPE_CHECKING:
    from downloady.db import IndexedFile

OK = "https://example.com/ok/1"
OK2 = "https://example.com/ok/2"
BLOCK = "https://example.com/block/1"
PLAYLIST = "https://example.com/playlist/1"


@dataclass
class Harness:
    manager: JobManager
    db: Database
    store: SettingsStore
    bus: EventBus
    router: FakeRouter

    async def add(self, *urls: str, preset: Preset = Preset.AUTO) -> list[Job]:
        return await self.manager.create_jobs(CreateJobsRequest(urls=list(urls), preset=preset))

    def job(self, job_id: str) -> Job:
        job = self.db.get_job(job_id)
        assert job is not None
        return job

    async def finished(self, job_id: str, timeout: float = 5.0) -> Job:
        await wait_for(
            lambda: self.job(job_id).status not in {JobStatus.QUEUED, JobStatus.RUNNING}, timeout
        )
        return self.job(job_id)

    def set_settings(self, **changes: Any) -> None:
        self.store.save(self.store.get().model_copy(update=changes))
        self.manager.notify_settings_changed()


async def wait_for(predicate: Callable[[], bool], timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("condition not met in time")


def make_parts(router: FakeRouter) -> tuple[Database, SettingsStore, EventBus, AppPaths]:
    paths = AppPaths.from_env()
    paths.ensure()
    return (
        Database(paths.db_file),
        SettingsStore(paths.settings_file, default_download_dir()),
        EventBus(),
        paths,
    )


@asynccontextmanager
async def harness(
    router: FakeRouter, *, resume: bool = True, **settings: Any
) -> AsyncIterator[Harness]:
    db, store, bus, paths = make_parts(router)
    store.save(store.get().model_copy(update=settings))
    manager = JobManager(db, store, router, bus, paths.thumbs_dir, stop_timeout=3.0)
    await manager.start(resume=resume)
    try:
        yield Harness(manager, db, store, bus, router)
    finally:
        await manager.stop()
        db.close()


def run(coro: Coroutine[Any, Any, None]) -> None:
    asyncio.run(coro)


def drain(sub: Subscription) -> list[tuple[str, str]]:
    events: list[tuple[str, str]] = []
    while not sub.queue.empty():
        event = sub.queue.get_nowait()
        if event is not None:
            events.append((event.name, event.data))
    return events


# --------------------------------------------------------------------------- single jobs


def test_single_job_completes_and_indexes_the_file(fake_router: FakeRouter) -> None:
    async def scenario() -> None:
        async with harness(fake_router) as h:
            sub = h.bus.subscribe()
            [job] = await h.add(OK)

            done = await h.finished(job.id)

            assert done.status == JobStatus.COMPLETED
            assert done.phase == JobPhase.DONE
            assert done.progress == 1.0
            assert done.finished_at is not None
            [item_id] = done.library_item_ids
            item = h.db.get_item(item_id)
            assert item is not None and item.file_size == 1024 and item.ext == "mp4"
            # The size shown for a finished job is the final file, not the last stream
            # yt-dlp reported (a 4K video used to show its 29 MB audio track).
            assert done.total_bytes == 1024 and done.downloaded_bytes == 1024
            names = [name for name, _ in drain(sub)]
            assert names[0] == "job" and "library" in names

    run(scenario())


@pytest.mark.parametrize(
    ("url", "code"),
    [
        ("https://example.com/fail/network/1", ErrorCode.NETWORK),
        ("https://example.com/fail/drm/1", ErrorCode.DRM),
        ("https://example.com/crash/1", ErrorCode.UNKNOWN),
        ("https://example.com/empty/1", ErrorCode.UNKNOWN),
    ],
)
def test_engine_failures_end_failed_with_error_code(
    fake_router: FakeRouter, url: str, code: ErrorCode
) -> None:
    async def scenario() -> None:
        async with harness(fake_router) as h:
            [job] = await h.add(url)

            done = await h.finished(job.id)

            assert done.status == JobStatus.FAILED
            assert done.error_code == code
            assert done.error

    run(scenario())


def test_inspect_failure_fails_the_job(fake_router: FakeRouter) -> None:
    fake_router.inspect_error[OK] = ErrorCode.BOT_CHECK

    async def scenario() -> None:
        async with harness(fake_router) as h:
            [job] = await h.add(OK)

            done = await h.finished(job.id)

            assert done.error_code == ErrorCode.BOT_CHECK
            assert fake_router.engine.calls == []

    run(scenario())


def test_unknown_engine_name_fails_as_unknown() -> None:
    router = FakeRouter(engine=FakeEngine(name="other"))
    router_get = router.get

    def broken_get(name: str) -> FakeEngine:
        return router_get(name + "-missing")

    router.get = broken_get  # type: ignore[method-assign]

    async def scenario() -> None:
        async with harness(router) as h:
            [job] = await h.add(OK)
            done = await h.finished(job.id)
            assert done.status == JobStatus.FAILED
            assert done.error_code == ErrorCode.UNKNOWN

    run(scenario())


# --------------------------------------------------------------------------- collections


def test_music_collection_mixed_results_writes_m3u_in_entry_order(
    downloady_dirs: Any,
) -> None:
    entries = [
        "https://example.com/ok/a",
        "https://example.com/fail/no_match/b",
        "https://example.com/ok/c",
    ]
    router = FakeRouter(
        engine=FakeEngine(kind=MediaKind.MUSIC),
        collections={PLAYLIST: entries},
        collection_kind=MediaKind.MUSIC,
    )

    async def scenario() -> None:
        async with harness(router, concurrency=1) as h:
            request = CreateJobsRequest(
                urls=[PLAYLIST],
                preset=Preset.AUDIO_MP3,
                options=JobOptions(max_height=720, sponsorblock="remove"),
            )
            [parent] = await h.manager.create_jobs(request)

            done = await h.finished(parent.id)

            assert done.status == JobStatus.COMPLETED
            assert done.is_collection and done.children_total == 3
            for ctx in router.engine.contexts:  # children inherit everything from the parent
                assert ctx.preset == Preset.AUDIO_MP3
                assert ctx.options == request.options
                assert ctx.playlist_title == "Synthetic Playlist"
                assert ctx.entry is not None and ctx.entry.url == ctx.url
            assert (done.children_done, done.children_failed) == (2, 1)
            assert router.inspect_calls == [PLAYLIST]  # children are never re-inspected
            listed, total = h.db.list_jobs(parent_id=parent.id)
            children = h.db.children(parent.id)
            assert total == 3
            assert [c.url for c in children] == entries
            assert [c.url for c in listed] == entries  # API lists children in entry order
            assert all(c.engine == "fake" and c.entry is not None for c in children)

    run(scenario())
    m3u = downloady_dirs.downloads / "Playlists" / "Synthetic Playlist.m3u8"
    lines = m3u.read_text().splitlines()
    assert lines == [
        "#EXTM3U",
        f"../{media_id_for(entries[0])}.mp4",
        f"../{media_id_for(entries[2])}.mp4",
    ]


def test_video_collection_writes_m3u_too(downloady_dirs: Any) -> None:
    router = FakeRouter(collections={PLAYLIST: [OK, OK2]})

    async def scenario() -> None:
        async with harness(router) as h:
            [parent] = await h.add(PLAYLIST)
            done = await h.finished(parent.id)
            assert done.status == JobStatus.COMPLETED

    run(scenario())
    playlists = list((downloady_dirs.downloads / "Playlists").glob("*.m3u8"))
    assert len(playlists) == 1
    lines = playlists[0].read_text(encoding="utf-8").splitlines()
    assert lines[0] == "#EXTM3U"
    assert len(lines) == 3  # header + two videos, in entry order


def test_collection_where_every_child_fails_is_failed_with_common_code() -> None:
    router = FakeRouter(
        collections={
            PLAYLIST: [
                "https://example.com/fail/geo_blocked/1",
                "https://example.com/fail/geo_blocked/2",
                "https://example.com/fail/network/3",
            ]
        }
    )

    async def scenario() -> None:
        async with harness(router) as h:
            [parent] = await h.add(PLAYLIST)
            done = await h.finished(parent.id)
            assert done.status == JobStatus.FAILED
            assert done.error_code == ErrorCode.GEO_BLOCKED

    run(scenario())


def test_empty_collection_fails_as_unavailable() -> None:
    router = FakeRouter(collections={PLAYLIST: []})

    async def scenario() -> None:
        async with harness(router) as h:
            [parent] = await h.add(PLAYLIST)
            done = await h.finished(parent.id)
            assert done.error_code == ErrorCode.UNAVAILABLE

    run(scenario())


# --------------------------------------------------------------------------- cancel


def test_cancel_running_job_stops_the_engine(fake_router: FakeRouter) -> None:
    async def scenario() -> None:
        async with harness(fake_router) as h:
            [job] = await h.add(BLOCK)
            await wait_for(lambda: fake_router.engine.active == 1)

            canceled = await h.manager.cancel(job.id)

            assert canceled.status == JobStatus.CANCELED
            await wait_for(lambda: fake_router.engine.active == 0)
            final = h.job(job.id)
            assert final.status == JobStatus.CANCELED
            assert final.error_code == ErrorCode.CANCELED
            with pytest.raises(JobConflictError):
                await h.manager.cancel(job.id)

    run(scenario())


def test_cancel_queued_job_never_downloads(fake_router: FakeRouter) -> None:
    async def scenario() -> None:
        async with harness(fake_router, concurrency=1) as h:
            blocker, queued = await h.add(BLOCK, OK)
            await wait_for(lambda: fake_router.engine.active == 1)

            await h.manager.cancel(queued.id)
            await h.manager.cancel(blocker.id)
            await wait_for(lambda: fake_router.engine.active == 0)
            await asyncio.sleep(0.1)

            assert h.job(queued.id).status == JobStatus.CANCELED
            assert OK not in fake_router.engine.calls

    run(scenario())


def test_cancel_collection_cancels_children() -> None:
    router = FakeRouter(collections={PLAYLIST: [BLOCK, "https://example.com/block/2"]})

    async def scenario() -> None:
        async with harness(router, concurrency=2) as h:
            [parent] = await h.add(PLAYLIST)
            await wait_for(lambda: router.engine.active == 2)

            await h.manager.cancel(parent.id)

            await wait_for(lambda: router.engine.active == 0)
            children = h.db.children(parent.id)
            assert {c.status for c in children} == {JobStatus.CANCELED}
            assert h.job(parent.id).status == JobStatus.CANCELED
            assert h.job(parent.id).children_failed == 2

    run(scenario())


def test_canceling_a_queued_child_updates_the_parent_immediately() -> None:
    blocker2 = "https://example.com/block/2"
    router = FakeRouter(collections={PLAYLIST: [BLOCK, OK, blocker2]})

    async def scenario() -> None:
        async with harness(router, concurrency=1) as h:
            [parent] = await h.add(PLAYLIST)
            await wait_for(lambda: router.engine.active == 1)
            running, queued, last = h.db.children(parent.id)

            await h.manager.cancel(queued.id)
            await h.manager.cancel(last.id)

            assert h.job(parent.id).children_failed == 2  # not stale
            await h.manager.cancel(running.id)
            done = await h.finished(parent.id)
            assert (done.status, done.children_failed) == (JobStatus.FAILED, 3)
            assert OK not in router.engine.calls

    run(scenario())


def test_parent_closes_when_its_children_are_canceled_while_queued() -> None:
    router = FakeRouter(collections={PLAYLIST: [OK, OK2]})

    async def scenario() -> None:
        async with harness(router, concurrency=1) as h:
            # FIFO: the playlist resolves first, then BLOCK takes the only slot, so both
            # children stay queued behind it and never run.
            parent, blocker = await h.add(PLAYLIST, BLOCK)
            await wait_for(lambda: router.engine.active == 1)
            children = h.db.children(parent.id)
            assert {c.status for c in children} == {JobStatus.QUEUED}

            for child in children:
                await h.manager.cancel(child.id)

            done = await h.finished(parent.id, timeout=2)
            assert (done.status, done.children_failed) == (JobStatus.FAILED, 2)
            assert done.error_code == ErrorCode.CANCELED
            await h.manager.cancel(blocker.id)

    run(scenario())


def test_unknown_job_raises_not_found(fake_router: FakeRouter) -> None:
    async def scenario() -> None:
        async with harness(fake_router) as h:
            with pytest.raises(JobNotFoundError):
                await h.manager.cancel("nope")
            with pytest.raises(JobNotFoundError):
                await h.manager.retry("nope")
            with pytest.raises(JobNotFoundError):
                await h.manager.remove("nope")

    run(scenario())


# --------------------------------------------------------------------------- retry


def test_retry_failed_job_succeeds_and_completed_job_conflicts(fake_router: FakeRouter) -> None:
    fake_router.engine.fail_first.add(OK)

    async def scenario() -> None:
        async with harness(fake_router) as h:
            [job] = await h.add(OK)
            assert (await h.finished(job.id)).status == JobStatus.FAILED

            retried = await h.manager.retry(job.id)

            assert retried.status == JobStatus.QUEUED and retried.error_code is None
            assert (await h.finished(job.id)).status == JobStatus.COMPLETED
            with pytest.raises(JobConflictError):
                await h.manager.retry(job.id)

    run(scenario())


def test_retry_collection_retries_only_failed_children() -> None:
    router = FakeRouter(collections={PLAYLIST: [OK, OK2]})
    router.engine.fail_first.add(OK2)

    async def scenario() -> None:
        async with harness(router) as h:
            [parent] = await h.add(PLAYLIST)
            first = await h.finished(parent.id)
            assert (first.status, first.children_done, first.children_failed) == (
                JobStatus.COMPLETED,
                1,
                1,
            )

            reopened = await h.manager.retry(parent.id)

            assert reopened.status == JobStatus.RUNNING
            done = await h.finished(parent.id)
            assert (done.children_done, done.children_failed) == (2, 0)
            assert router.engine.calls.count(OK) == 1
            with pytest.raises(JobConflictError):
                await h.manager.retry(parent.id)

    run(scenario())


def test_retry_child_reopens_finished_parent() -> None:
    router = FakeRouter(collections={PLAYLIST: [OK]})
    router.engine.fail_first.add(OK)

    async def scenario() -> None:
        async with harness(router) as h:
            [parent] = await h.add(PLAYLIST)
            assert (await h.finished(parent.id)).status == JobStatus.FAILED
            [child] = h.db.children(parent.id)

            await h.manager.retry(child.id)

            done = await h.finished(parent.id)
            assert done.status == JobStatus.COMPLETED

    run(scenario())


# --------------------------------------------------------------------------- dedupe


def test_existing_item_is_skipped_when_skip_existing(fake_router: FakeRouter) -> None:
    async def scenario() -> None:
        async with harness(fake_router) as h:
            [first] = await h.add(OK)
            first_done = await h.finished(first.id)

            [second] = await h.add(OK)
            second_done = await h.finished(second.id)

            assert second_done.status == JobStatus.SKIPPED
            assert second_done.library_item_ids == first_done.library_item_ids
            assert fake_router.engine.calls == [OK]

    run(scenario())


def test_audio_preset_is_not_deduped_against_video(fake_router: FakeRouter) -> None:
    async def scenario() -> None:
        async with harness(fake_router) as h:
            [first] = await h.add(OK)
            await h.finished(first.id)

            [second] = await h.add(OK, preset=Preset.AUDIO_BEST)

            assert (await h.finished(second.id)).status == JobStatus.COMPLETED
            assert fake_router.engine.calls == [OK, OK]

    run(scenario())


def test_skip_existing_off_downloads_again(fake_router: FakeRouter) -> None:
    async def scenario() -> None:
        async with harness(fake_router, skip_existing=False) as h:
            [first] = await h.add(OK)
            await h.finished(first.id)
            [second] = await h.add(OK)
            assert (await h.finished(second.id)).status == JobStatus.COMPLETED
            assert len(fake_router.engine.calls) == 2

    run(scenario())


def test_missing_file_is_not_treated_as_existing(fake_router: FakeRouter) -> None:
    async def scenario() -> None:
        async with harness(fake_router) as h:
            [first] = await h.add(OK)
            done = await h.finished(first.id)
            item = h.db.get_item(done.library_item_ids[0])
            assert item is not None
            Path(item.file_path).unlink()

            [second] = await h.add(OK)

            assert (await h.finished(second.id)).status == JobStatus.COMPLETED

    run(scenario())


@pytest.mark.parametrize(
    ("preset", "kind", "expected"),
    [
        (Preset.AUTO, MediaKind.MUSIC, "audio"),
        (Preset.AUTO, MediaKind.VIDEO, "video"),
        (Preset.AUTO, MediaKind.AUDIO, "audio"),
        (Preset.AUDIO_MP3, MediaKind.VIDEO, "audio"),
        (Preset.VIDEO_COMPAT, MediaKind.VIDEO, "video"),
        (Preset.AUTO, MediaKind.IMAGE, "image"),
        (Preset.AUTO, MediaKind.FILE, "file"),
        (Preset.AUDIO_MP3, MediaKind.FILE, "file"),
        (Preset.VIDEO_BEST, MediaKind.IMAGE, "image"),
        (Preset.AUTO, None, None),
    ],
)
def test_dedupe_family(preset: Preset, kind: MediaKind | None, expected: str | None) -> None:
    family = dedupe_family(Job(id="x", url=OK, preset=preset, kind=kind))
    names = {
        MediaKind.MUSIC: "audio",
        MediaKind.VIDEO: "video",
        MediaKind.IMAGE: "image",
        MediaKind.FILE: "file",
    }
    found = None if family is None else next(names[k] for k in names if k in family)
    assert found == expected


SLOW = "https://example.com/slow/1"
BLOCK2 = "https://example.com/block/2"


def test_same_media_twice_at_once_downloads_once(fake_router: FakeRouter) -> None:
    async def scenario() -> None:
        async with harness(fake_router, concurrency=2) as h:
            # Act: the same URL sent twice, both picked up at once.
            [first] = await h.add(SLOW)
            [second] = await h.add(SLOW)
            a = await h.finished(first.id)
            b = await h.finished(second.id)

            # Assert: one download; the twin waits and links to the same item.
            assert fake_router.engine.calls == [SLOW]
            assert (a.status, b.status) == (JobStatus.COMPLETED, JobStatus.SKIPPED)
            assert b.library_item_ids == a.library_item_ids

    run(scenario())


def test_same_media_with_skip_existing_off_runs_one_at_a_time(fake_router: FakeRouter) -> None:
    async def scenario() -> None:
        async with harness(fake_router, concurrency=2, skip_existing=False) as h:
            [first] = await h.add(SLOW)
            [second] = await h.add(SLOW)

            a = await h.finished(first.id)
            b = await h.finished(second.id)

            assert (a.status, b.status) == (JobStatus.COMPLETED, JobStatus.COMPLETED)
            assert fake_router.engine.calls == [SLOW, SLOW]
            assert fake_router.engine.max_active == 1

    run(scenario())


def test_job_waiting_for_its_twin_can_be_canceled(fake_router: FakeRouter) -> None:
    async def scenario() -> None:
        async with harness(fake_router, concurrency=2) as h:
            [first] = await h.add(BLOCK)
            await wait_for(fake_router.engine.started.is_set)
            [second] = await h.add(BLOCK)
            await wait_for(lambda: h.job(second.id).status == JobStatus.RUNNING)

            await h.manager.cancel(second.id)
            waiting = await h.finished(second.id, timeout=2.0)
            await h.manager.cancel(first.id)
            await h.finished(first.id)

            assert waiting.status == JobStatus.CANCELED
            assert fake_router.engine.calls == [BLOCK]

    run(scenario())


def test_twin_downloads_itself_when_the_first_one_fails(fake_router: FakeRouter) -> None:
    async def scenario() -> None:
        fake_router.engine.fail_first = {SLOW}
        async with harness(fake_router, concurrency=2) as h:
            [first] = await h.add(SLOW)
            [second] = await h.add(SLOW)

            a = await h.finished(first.id)
            b = await h.finished(second.id)

            # The first attempt fails only after its slow start, so the twin really waited.
            assert (a.status, b.status) == (JobStatus.FAILED, JobStatus.COMPLETED)
            assert fake_router.engine.calls == [SLOW, SLOW]
            assert fake_router.engine.max_active == 1

    run(scenario())


@dataclass
class GalleryFake(FakeEngine):
    """Like the gallery engine: one row per picture, ``<id>:<n>``. ``total`` pictures; the
    first call only gets ``first_run`` of them (gallery-dl exited early). Pictures already
    on disk are skipped; like ``downloaded_files``, a run returns only the new ones when
    there are any, else the ones it skipped. ``ids`` overrides the gallery id per URL."""

    total: int = 2
    first_run: int | None = None
    ids: ClassVar[dict[str, str]] = {}

    def _behave(self, ctx: DownloadContext) -> list[NewLibraryItem]:
        if "/slow/" in ctx.url:
            time.sleep(self.slow_seconds)
        folder = Path(ctx.settings.download_dir) / "Images"
        folder.mkdir(parents=True, exist_ok=True)
        gallery_id = self.ids.get(ctx.url, media_id_for(ctx.url))
        count = self.first_run if self.first_run and len(self.calls) == 1 else self.total
        paths = [folder / f"{gallery_id}_{n}.jpg" for n in range(1, count + 1)]
        new = [p for p in paths if not p.exists()]
        for path in new:
            path.write_bytes(b"img")
        files = new or paths
        return [
            NewLibraryItem(
                kind=MediaKind.IMAGE,
                file_path=str(path),
                title=f"Gallery ({index}/{len(files)})",
                platform=detect_platform(ctx.url)[0],
                source_url=ctx.url,
                media_id=f"{gallery_id}:{index}" if len(files) > 1 else gallery_id,
            )
            for index, path in enumerate(files, start=1)
        ]


@dataclass
class GalleryRouter(FakeRouter):
    """Inspect gives the gallery id of ``GalleryFake.ids`` (the first post's id)."""

    def inspect(self, url: str, settings: Any) -> Any:
        result = super().inspect(url, settings)
        return result.model_copy(update={"media_id": GalleryFake.ids.get(url, result.media_id)})


def gallery_router(**fields: Any) -> GalleryRouter:
    GalleryFake.ids = {}
    return GalleryRouter(engine=GalleryFake(name="gallery", kind=MediaKind.IMAGE, **fields))


def test_adding_the_same_gallery_again_runs_it_and_reuses_its_rows() -> None:
    router = gallery_router()

    async def scenario() -> None:
        async with harness(router) as h:
            [first] = await h.add(OK)
            a = await h.finished(first.id)
            [second] = await h.add(OK)
            b = await h.finished(second.id)

            assert b.status == JobStatus.COMPLETED
            assert router.engine.calls == [OK, OK]
            assert b.library_item_ids == a.library_item_ids
            assert h.db.list_items(LibraryQuery())[1] == 2

    run(scenario())


def test_a_partial_gallery_is_finished_when_added_again() -> None:
    # gallery-dl stopped after 1 of 3 pictures (the job still completed, with 1 row
    # whose media id is the bare gallery id).
    router = gallery_router(total=3, first_run=1)

    async def scenario() -> None:
        async with harness(router) as h:
            [first] = await h.add(OK)
            a = await h.finished(first.id)
            [second] = await h.add(OK)
            b = await h.finished(second.id)

            assert (a.status, b.status) == (JobStatus.COMPLETED, JobStatus.COMPLETED)
            assert router.engine.calls == [OK, OK]
            assert len(list((Path(h.store.get().download_dir) / "Images").iterdir())) == 3
            assert h.db.list_items(LibraryQuery())[1] == 3

    run(scenario())


def test_a_profile_is_not_skipped_because_its_first_post_is_in_the_library() -> None:
    # The first post is a single picture, so its row has the bare id the profile reports
    # (an exact match: only the "galleries always run" rule keeps the profile running).
    post, profile = "https://example.com/ok/post", "https://example.com/ok/profile"
    router = gallery_router(total=3, first_run=1)
    GalleryFake.ids = {post: "abc123", profile: "abc123"}  # the profile's first post

    async def scenario() -> None:
        async with harness(router) as h:
            [first] = await h.add(post)
            a = await h.finished(first.id)
            assert h.db.find_existing("generic", "abc123", IMAGE_FAMILY) is not None
            [second] = await h.add(profile)
            b = await h.finished(second.id)

            assert (a.status, b.status) == (JobStatus.COMPLETED, JobStatus.COMPLETED)
            assert router.engine.calls == [post, profile]
            assert h.db.list_items(LibraryQuery())[1] == 3

    run(scenario())


def test_a_refreshed_gallery_row_keeps_its_media_id() -> None:
    # gallery-dl numbers the files it reports per run, so the same picture can come back
    # as "<id>:2" after being "<id>:1": the row keeps the id it was stored with.
    router = gallery_router(total=3, first_run=1)

    async def scenario() -> None:
        async with harness(router) as h:
            ids: list[dict[str, str | None]] = []
            for _run in range(3):
                [job] = await h.add(OK)
                assert (await h.finished(job.id)).status == JobStatus.COMPLETED
                items = h.db.list_items(LibraryQuery())[0]
                ids.append({item.file_path: item.media_id for item in items})

            assert router.engine.calls == [OK, OK, OK]
            assert len(ids[1]) == 3
            assert ids[2] == ids[1]

    run(scenario())


def test_the_same_gallery_twice_at_once_still_runs_one_at_a_time() -> None:
    router = gallery_router()

    async def scenario() -> None:
        async with harness(router, concurrency=2) as h:
            [first] = await h.add(SLOW)
            [second] = await h.add(SLOW)
            a = await h.finished(first.id)
            b = await h.finished(second.id)

            assert (a.status, b.status) == (JobStatus.COMPLETED, JobStatus.COMPLETED)
            assert router.engine.calls == [SLOW, SLOW]
            assert router.engine.max_active == 1
            assert b.library_item_ids == a.library_item_ids

    run(scenario())


@dataclass
class ListingFake(GalleryFake):
    """Like gallery-dl on a profile or listing: one picture per post, named after the
    post, so a file stays put while the gallery id reported for it (the listing's first
    post, numbered per run) changes from run to run. ``posts`` gives each URL's posts,
    newest first."""

    posts: ClassVar[dict[str, list[str]]] = {}

    def _behave(self, ctx: DownloadContext) -> list[NewLibraryItem]:
        folder = Path(ctx.settings.download_dir) / "Images"
        folder.mkdir(parents=True, exist_ok=True)
        posts = self.posts[ctx.url]
        paths = [folder / f"{post}.jpg" for post in posts]
        new = [p for p in paths if not p.exists()]
        for path in new:
            path.write_bytes(b"img")
        files = new or paths
        return [
            NewLibraryItem(
                kind=MediaKind.IMAGE,
                file_path=str(path),
                title=f"Listing ({index}/{len(files)})",
                platform=detect_platform(ctx.url)[0],
                source_url=ctx.url,
                media_id=f"{posts[0]}:{index}" if len(files) > 1 else posts[0],
            )
            for index, path in enumerate(files, start=1)
        ]


def listing_router() -> GalleryRouter:
    GalleryFake.ids, ListingFake.posts = {}, {}
    return GalleryRouter(engine=ListingFake(name="gallery", kind=MediaKind.IMAGE))


def rows_of(h: Harness, job: Job) -> dict[str, LibraryItem | None]:
    return {item_id: h.db.get_item(item_id) for item_id in job.library_item_ids}


def test_checking_a_profile_again_keeps_its_rows_ids_dates_and_media_ids() -> None:
    # Run 2 finds a new top post (the profile's gallery id changes); run 3 finds nothing
    # new, so gallery-dl reports every file it skipped, numbered under the new id.
    profile = "https://example.com/ok/profile"
    router = listing_router()

    async def scenario() -> None:
        async with harness(router) as h:
            jobs: list[Job] = []
            before: dict[str, LibraryItem | None] = {}
            for posts in (["p1a", "p1b"], ["p2", "p1a", "p1b"], ["p2", "p1a", "p1b"]):
                ListingFake.posts = {profile: posts}
                [job] = await h.add(profile)
                jobs.append(await h.finished(job.id))
                if len(jobs) == 1:
                    before = rows_of(h, jobs[0])

            assert [j.status for j in jobs] == [JobStatus.COMPLETED] * 3
            for item_id, old in before.items():
                row = h.db.get_item(item_id)
                assert old is not None and row is not None
                assert (row.created_at, row.media_id) == (old.created_at, old.media_id)
            assert set(jobs[0].library_item_ids) <= set(jobs[2].library_item_ids)
            assert h.db.list_items(LibraryQuery())[1] == 3

    run(scenario())


def test_checking_a_listing_again_keeps_the_rows_of_a_post_it_contains() -> None:
    # The post's pictures were downloaded first; checking the listing twice (the second
    # time nothing is new) reports them under the listing's gallery id and URL.
    post, listing = "https://example.com/ok/post", "https://example.com/ok/listing"
    router = listing_router()
    ListingFake.posts = {post: ["abc_1", "abc_2"], listing: ["xyz", "abc_1", "abc_2"]}

    async def scenario() -> None:
        async with harness(router) as h:
            [first] = await h.add(post)
            a = await h.finished(first.id)
            before = rows_of(h, a)
            for _run in range(2):
                [job] = await h.add(listing)
                last = await h.finished(job.id)

            assert last.status == JobStatus.COMPLETED
            for item_id, old in before.items():
                row = h.db.get_item(item_id)
                assert old is not None and row is not None, "the post's link is dangling"
                assert row.created_at == old.created_at
                # The file is described by the run that reported it last: nothing stale.
                assert (row.source_url, row.job_id) == (listing, last.id)
                assert row.media_id is not None and row.media_id.startswith("xyz:")
            assert set(a.library_item_ids) <= set(last.library_item_ids)
            assert h.db.list_items(LibraryQuery())[1] == 3

    run(scenario())


def _row(**fields: Any) -> LibraryItem:
    base: dict[str, Any] = {
        "id": "r1",
        "kind": MediaKind.IMAGE,
        "file_path": "/x/a.jpg",
        "title": "a",
        "platform": "reddit",
        "source_url": "https://example.com/u",
        "media_id": "g:1",
        "file_size": 3,
        "ext": "jpg",
        "created_at": "2026-01-01T00:00:00Z",
    }
    return LibraryItem.model_validate({**base, **fields})


def _new(row: LibraryItem, **fields: Any) -> NewLibraryItem:
    return as_new(row).model_copy(update=fields)


@pytest.mark.parametrize(
    ("changes", "gallery", "same"),
    [
        ({"media_id": "g:2"}, False, True),  # another number of the same gallery
        ({"media_id": "g:2", "platform": "imgur"}, False, False),  # another site
        ({"media_id": "h:1"}, False, False),  # another gallery
        ({"media_id": "h:1"}, True, True),  # gallery-dl renumbered the same URL's files
        ({"media_id": "h:1", "source_url": "https://example.com/v"}, True, False),
        ({"media_id": "h:1", "platform": "imgur"}, True, False),
    ],
)
def test_same_media(changes: dict[str, Any], gallery: bool, same: bool) -> None:
    known = _row()

    assert _same_media(known, _new(known, **changes), gallery=gallery) is same


def test_a_file_of_another_site_at_a_rows_path_takes_the_new_media_id() -> None:
    router = FakeRouter(engine=FakeEngine())

    async def scenario() -> None:
        async with harness(router) as h:
            path = Path(h.store.get().download_dir) / "a.jpg"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"img")
            old = h.db.insert_item(_new(_row(), file_path=str(path)), job_id="j1")

            new = _new(old, platform="imgur", media_id="g:2", source_url="https://i.example/g")
            item = await asyncio.to_thread(h.manager._index, new, "j2", gallery=False)

            assert (item.id, item.created_at) == (old.id, old.created_at)
            assert (item.platform, item.media_id, item.source_url) == (
                "imgur",
                "g:2",
                "https://i.example/g",
            )
            assert h.db.get_item(old.id) == item

    run(scenario())


def test_indexing_a_file_again_for_the_same_job_keeps_its_thumbnail() -> None:
    # A retried job names its thumbnail after its id again: the refreshed row uses it.
    router = FakeRouter(engine=FakeEngine())

    async def scenario() -> None:
        async with harness(router) as h:
            path = Path(h.store.get().download_dir) / "a.jpg"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"img")
            thumbs = h.manager._thumbs_dir
            thumbs.mkdir(parents=True, exist_ok=True)
            thumb = thumbs / "j1.jpg"
            thumb.write_bytes(b"\xff\xd8\xff")
            new = _new(_row(), file_path=str(path), thumbnail_path=str(thumb))

            first = await asyncio.to_thread(h.manager._index, new, "j1", gallery=False)
            again = await asyncio.to_thread(h.manager._index, new, "j1", gallery=False)

            assert again.id == first.id and again.thumbnail_path == str(thumb)
            assert thumb.is_file()

    run(scenario())


def test_a_file_already_in_the_library_is_not_indexed_twice() -> None:
    # gallery-dl reports files it skipped ("# path"): they must not become new rows.
    router = FakeRouter(engine=GalleryFake(kind=MediaKind.IMAGE))

    async def scenario() -> None:
        async with harness(router, skip_existing=False) as h:
            [first] = await h.add(OK)
            a = await h.finished(first.id)
            [second] = await h.add(OK)
            b = await h.finished(second.id)

            assert router.engine.calls == [OK, OK]
            assert b.library_item_ids == a.library_item_ids
            assert h.db.list_items(LibraryQuery())[1] == 2

    run(scenario())


class SameNameFake(FakeEngine):
    """Writes every download to ``Files/<the URL's file name>`` (like two hosts serving
    the same name), 1000 bytes times the call number, with a thumbnail per job."""

    def _write(self, ctx: DownloadContext) -> NewLibraryItem:
        item = super()._write(ctx)
        path = Path(ctx.settings.download_dir) / "Files" / Path(urlsplit(ctx.url).path).name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"\x01" * 1000 * len(self.calls))
        Path(item.file_path).unlink()
        ctx.thumbs_dir.mkdir(parents=True, exist_ok=True)
        thumb = ctx.thumbs_dir / f"{ctx.job_id}.jpg"
        thumb.write_bytes(b"\xff\xd8\xff")
        return item.model_copy(
            update={
                "file_path": str(path),
                "title": f"{item.title} #{len(self.calls)}",
                "thumbnail_path": str(thumb),
            }
        )


A_PDF = "https://a.example/ok/report.pdf"
B_PDF = "https://b.example/ok/report.pdf"


def library_events(sub: Subscription) -> list[tuple[str, str]]:
    return [
        (json.loads(data)["action"], json.loads(data)["item"]["id"])
        for name, data in drain(sub)
        if name == "library"
    ]


def test_a_different_download_at_a_stale_rows_path_takes_over_its_row() -> None:
    router = FakeRouter(engine=SameNameFake(kind=MediaKind.FILE))

    async def scenario() -> None:
        async with harness(router) as h:
            # Arrange: A is downloaded, then its file is deleted outside Downloady.
            [first] = await h.add(A_PDF)
            a = await h.finished(first.id)
            stale = h.db.get_item(a.library_item_ids[0])
            assert stale is not None and stale.thumbnail_path is not None
            Path(stale.file_path).unlink()
            sub = h.bus.subscribe()

            # Act: B renders the same name.
            [second] = await h.add(B_PDF)
            b = await h.finished(second.id)

            # Assert: the row keeps its id and date but says only B's data; A's thumbnail
            # is gone.
            assert b.library_item_ids == [stale.id]
            row = h.db.get_item(stale.id)
            assert row is not None and row.created_at == stale.created_at
            assert (row.media_id, row.source_url, row.job_id, row.title) == (
                media_id_for(B_PDF),
                B_PDF,
                b.id,
                f"Clip {media_id_for(B_PDF)} #2",
            )
            assert row.file_size == Path(row.file_path).stat().st_size == 2000
            assert b.total_bytes == 2000
            assert h.db.list_items(LibraryQuery())[1] == 1
            assert row.thumbnail_path is not None and Path(row.thumbnail_path).is_file()
            assert not Path(stale.thumbnail_path).exists()
            assert library_events(sub) == [("updated", stale.id)]
            assert h.db.find_existing("generic", media_id_for(A_PDF), FILE_FAMILY) is None
            assert h.db.find_existing("generic", media_id_for(B_PDF), FILE_FAMILY) == row

    run(scenario())


class LiveFake(SameNameFake):
    """The same URL gives other media on every call (a "latest video" or live link)."""

    def _write(self, ctx: DownloadContext) -> NewLibraryItem:
        item = super()._write(ctx)
        return item.model_copy(update={"media_id": f"live-{len(self.calls)}"})


def test_a_url_that_now_gives_other_media_takes_the_new_media_id() -> None:
    # Only a gallery job counts its URL's files as the same media: here the old id would
    # make the dedupe check skip the media the file used to hold.
    router = FakeRouter(engine=LiveFake(kind=MediaKind.FILE))

    async def scenario() -> None:
        async with harness(router, skip_existing=False) as h:
            [first] = await h.add(A_PDF)
            a = await h.finished(first.id)
            [second] = await h.add(A_PDF)
            b = await h.finished(second.id)

            assert b.library_item_ids == a.library_item_ids
            row = h.db.get_item(b.library_item_ids[0])
            assert row is not None and row.media_id == "live-2"
            assert h.db.find_existing("generic", "live-1", FILE_FAMILY) is None

    run(scenario())


def test_the_same_media_downloaded_again_after_a_delete_refreshes_its_row() -> None:
    router = FakeRouter(engine=SameNameFake(kind=MediaKind.FILE))

    async def scenario() -> None:
        async with harness(router) as h:
            [first] = await h.add(A_PDF)
            a = await h.finished(first.id)
            old = h.db.get_item(a.library_item_ids[0])
            assert old is not None and old.thumbnail_path is not None
            Path(old.file_path).unlink()
            sub = h.bus.subscribe()

            [second] = await h.add(A_PDF)
            b = await h.finished(second.id)

            assert b.status == JobStatus.COMPLETED
            assert b.library_item_ids == [old.id]
            row = h.db.get_item(old.id)
            assert row is not None
            assert (row.file_size, row.job_id, row.created_at) == (2000, b.id, old.created_at)
            assert row.title.endswith("#2")
            assert row.thumbnail_path is not None and Path(row.thumbnail_path).is_file()
            assert row.thumbnail_path != old.thumbnail_path
            assert not Path(old.thumbnail_path).exists()
            assert library_events(sub) == [("updated", old.id)]

    run(scenario())


def as_new(item: LibraryItem) -> NewLibraryItem:
    return NewLibraryItem.model_validate(item.model_dump(include=set(NewLibraryItem.model_fields)))


def test_two_downloads_indexing_one_file_at_once_leave_one_row(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Two jobs that are not twins (other media ids) report the same file at the same time.
    # Both index in worker threads and try to meet right after their path lookup and
    # right before building their row: a lookup that is not atomic with its write lets
    # both meet and both insert; atomic, the second waits and the meeting times out.
    router = FakeRouter(engine=SameNameFake(kind=MediaKind.FILE))
    meeting = threading.Barrier(2, timeout=1.0)
    lookup, build_row = Database._rows_for_file, db_module._library_item

    def meet() -> None:
        with contextlib.suppress(threading.BrokenBarrierError):
            meeting.wait()

    def lookup_then_meet(*args: Any, **kwargs: Any) -> list[LibraryItem]:
        rows = lookup(*args, **kwargs)
        meet()
        return rows

    def meet_then_build_row(*args: Any, **kwargs: Any) -> LibraryItem:
        meet()
        return build_row(*args, **kwargs)

    monkeypatch.setattr(Database, "_rows_for_file", lookup_then_meet)
    monkeypatch.setattr(db_module, "_library_item", meet_then_build_row)

    async def scenario() -> None:
        async with harness(router, concurrency=2) as h:
            first, second = await h.add(A_PDF, B_PDF)
            a = await h.finished(first.id)
            b = await h.finished(second.id)

            assert (a.status, b.status) == (JobStatus.COMPLETED, JobStatus.COMPLETED)
            items, total = h.db.list_items(LibraryQuery())
            assert total == 1, [(i.media_id, i.file_path) for i in items]

    run(scenario())


def test_every_stale_row_at_a_reused_path_is_dropped() -> None:
    router = FakeRouter(engine=SameNameFake(kind=MediaKind.FILE))

    async def scenario() -> None:
        async with harness(router) as h:
            # Arrange: two rows for A's file (older versions added one per gallery run),
            # then the file is deleted outside Downloady.
            [first] = await h.add(A_PDF)
            a = await h.finished(first.id)
            old = h.db.get_item(a.library_item_ids[0])
            assert old is not None
            extra = h.db.insert_item(as_new(old), job_id=a.id)
            Path(old.file_path).unlink()
            sub = h.bus.subscribe()

            # Act: other media takes the name.
            [second] = await h.add(B_PDF)
            b = await h.finished(second.id)

            # Assert: no row keeps A's data for B's bytes.
            assert b.library_item_ids == [old.id]
            items, total = h.db.list_items(LibraryQuery())
            assert total == 1 and items[0].id == old.id
            assert items[0].source_url == B_PDF
            assert h.db.find_existing("generic", media_id_for(A_PDF), FILE_FAMILY) is None
            assert library_events(sub) == [("removed", extra.id), ("updated", old.id)]

    run(scenario())


def test_the_same_media_again_keeps_one_of_its_duplicate_rows() -> None:
    router = FakeRouter(engine=SameNameFake(kind=MediaKind.FILE))

    async def scenario() -> None:
        async with harness(router) as h:
            [first] = await h.add(A_PDF)
            a = await h.finished(first.id)
            old = h.db.get_item(a.library_item_ids[0])
            assert old is not None
            extra = h.db.insert_item(as_new(old), job_id=a.id)
            sub = h.bus.subscribe()

            [second] = await h.add(A_PDF)
            b = await h.finished(second.id)

            assert b.status == JobStatus.SKIPPED  # the file is still there
            Path(old.file_path).unlink()
            [third] = await h.add(A_PDF)
            c = await h.finished(third.id)

            assert c.library_item_ids == [old.id]
            assert h.db.get_item(extra.id) is None
            assert h.db.list_items(LibraryQuery())[1] == 1
            assert library_events(sub) == [("removed", extra.id), ("updated", old.id)]

    run(scenario())


C_PDF = "https://c.example/ok/Report.pdf"


def _case_insensitive(folder: Path) -> bool:
    folder.mkdir(parents=True, exist_ok=True)
    probe = folder / "case-probe"
    probe.touch()
    try:
        return (folder / "CASE-PROBE").exists()
    finally:
        probe.unlink()


def test_other_media_under_another_case_of_a_stale_name_takes_over_its_row(
    downloady_dirs: Any,
) -> None:
    if not _case_insensitive(downloady_dirs.downloads):
        pytest.skip("the temp volume is case-sensitive")
    router = FakeRouter(engine=SameNameFake(kind=MediaKind.FILE))

    async def scenario() -> None:
        async with harness(router) as h:
            [first] = await h.add(A_PDF)
            a = await h.finished(first.id)
            stale = h.db.get_item(a.library_item_ids[0])
            assert stale is not None
            Path(stale.file_path).unlink()

            # "Report.pdf" is the stale row's "report.pdf" on this disk.
            [second] = await h.add(C_PDF)
            c = await h.finished(second.id)

            assert c.library_item_ids == [stale.id]
            items, total = h.db.list_items(LibraryQuery())
            assert total == 1 and items[0].id == stale.id
            assert Path(items[0].file_path).name == "Report.pdf"
            assert (items[0].source_url, items[0].job_id) == (C_PDF, c.id)
            assert h.db.find_existing("generic", media_id_for(A_PDF), FILE_FAMILY) is None

    run(scenario())


def _other_file(_self: Path, _other: str) -> bool:
    return False


def _no_such_file(self: Path, _other: str) -> bool:
    raise FileNotFoundError(self)


@pytest.mark.parametrize("samefile", [_other_file, _no_such_file])
def test_a_name_differing_only_in_case_is_another_file_on_a_case_sensitive_disk(
    monkeypatch: pytest.MonkeyPatch, samefile: Callable[[Path, str], bool]
) -> None:
    # On Linux "Report.pdf" and "report.pdf" are two files (or the stale one is gone):
    # neither row is touched.
    monkeypatch.setattr(Path, "samefile", samefile)
    router = FakeRouter(engine=SameNameFake(kind=MediaKind.FILE))

    async def scenario() -> None:
        async with harness(router, skip_existing=False) as h:
            [first] = await h.add(A_PDF)
            a = await h.finished(first.id)
            [second] = await h.add(C_PDF)
            c = await h.finished(second.id)

            kept = h.db.get_item(a.library_item_ids[0])
            assert kept is not None and kept.media_id == media_id_for(A_PDF)
            assert c.library_item_ids != a.library_item_ids
            assert h.db.list_items(LibraryQuery())[1] == 2

    run(scenario())


def test_produced_files_are_indexed_off_the_event_loop(fake_router: FakeRouter) -> None:
    async def scenario() -> None:
        async with harness(fake_router) as h:
            on_loop: list[bool] = []
            index_file = h.db.index_file

            def spy(new: NewLibraryItem, **kwargs: Any) -> IndexedFile:
                on_loop.append(_running_loop() is not None)
                return index_file(new, **kwargs)

            h.db.index_file = spy  # type: ignore[method-assign]
            [job] = await h.add(OK)

            assert (await h.finished(job.id)).status == JobStatus.COMPLETED
            assert on_loop == [False]

    run(scenario())


def _running_loop() -> asyncio.AbstractEventLoop | None:
    try:
        return asyncio.get_running_loop()
    except RuntimeError:
        return None


class ClaimingFake(FakeEngine):
    """Claims its target name, then fails."""

    claimed: ClassVar[list[Path]] = []

    def _behave(self, ctx: DownloadContext) -> list[NewLibraryItem]:
        self.claimed.append(claim_path(ctx.job_id, Path(ctx.settings.download_dir) / "x.mp4"))
        raise EngineError(ErrorCode.NETWORK, "fake failure after claiming")


def test_path_claims_are_released_when_the_job_ends() -> None:
    router = FakeRouter(engine=ClaimingFake())

    async def scenario() -> None:
        async with harness(router) as h:
            [job] = await h.add(OK)
            assert (await h.finished(job.id)).status == JobStatus.FAILED

            assert claim_path("someone-else", ClaimingFake.claimed[0]) == ClaimingFake.claimed[0]

    run(scenario())


# --------------------------------------------------------------------------- recovery / stop


def test_stop_leaves_running_job_queued(fake_router: FakeRouter) -> None:
    async def scenario() -> None:
        db, store, bus, paths = make_parts(fake_router)
        manager = JobManager(db, store, fake_router, bus, paths.thumbs_dir)
        await manager.start()
        [job] = await manager.create_jobs(CreateJobsRequest(urls=[BLOCK]))
        await wait_for(lambda: fake_router.engine.active == 1)

        await manager.stop()

        stored = db.get_job(job.id)
        db.close()
        assert stored is not None and stored.status == JobStatus.QUEUED
        assert fake_router.engine.active == 0

    run(scenario())


def test_restart_requeues_interrupted_jobs(fake_router: FakeRouter) -> None:
    async def scenario() -> None:
        db, _store, _bus, _paths = make_parts(fake_router)
        running = Job(id="r1", url=OK, status=JobStatus.RUNNING, phase=JobPhase.DOWNLOADING)
        queued = Job(id="q1", url=OK2)
        db.insert_job(running)
        db.insert_job(queued)

        db.close()

        async with harness(fake_router) as h:
            assert (await h.finished("r1")).status == JobStatus.COMPLETED
            assert (await h.finished("q1")).status == JobStatus.COMPLETED

    run(scenario())


def test_restart_resumes_collection_without_reinspecting(fake_router: FakeRouter) -> None:
    async def scenario() -> None:
        db, _store, _bus, _paths = make_parts(fake_router)
        parent = Job(
            id="p1",
            url=PLAYLIST,
            status=JobStatus.RUNNING,
            phase=JobPhase.WAITING_CHILDREN,
            is_collection=True,
            children_total=2,
            engine="fake",
        )
        done_child = Job(id="c1", parent_id="p1", url=OK, engine="fake", status=JobStatus.COMPLETED)
        pending_child = Job(
            id="c2",
            parent_id="p1",
            url=OK2,
            engine="fake",
            status=JobStatus.RUNNING,
            entry=EntryMeta(url=OK2, media_id="m2", title="Two"),
        )
        db.insert_job(parent)
        db.insert_jobs([done_child, pending_child])

        db.close()

        async with harness(fake_router) as h:
            done = await h.finished("p1")
            assert done.status == JobStatus.COMPLETED
            assert done.children_done == 2
            assert fake_router.inspect_calls == []
            assert fake_router.engine.calls == [OK2]

    run(scenario())


def test_cli_mode_does_not_resume_other_jobs(fake_router: FakeRouter) -> None:
    async def scenario() -> None:
        db, _store, _bus, _paths = make_parts(fake_router)
        db.insert_job(Job(id="server-job", url=OK))

        db.close()

        async with harness(fake_router, resume=False) as h:
            await asyncio.sleep(0.1)
            assert h.job("server-job").status == JobStatus.QUEUED

    run(scenario())


# --------------------------------------------------------------------------- concurrency


def test_concurrency_limit_is_respected_and_changes_live(fake_router: FakeRouter) -> None:
    urls = [f"https://example.com/block/{i}" for i in range(4)]

    async def scenario() -> None:
        async with harness(fake_router, concurrency=1) as h:
            jobs = await h.add(*urls)
            await wait_for(lambda: fake_router.engine.active == 1)
            await asyncio.sleep(0.15)
            assert fake_router.engine.active == 1

            h.set_settings(concurrency=3)

            await wait_for(lambda: fake_router.engine.active == 3)
            await asyncio.sleep(0.1)
            assert fake_router.engine.max_active == 3
            for job in jobs:
                await h.manager.cancel(job.id)
            await wait_for(lambda: fake_router.engine.active == 0)

    run(scenario())


def test_collection_parent_with_concurrency_one_does_not_deadlock() -> None:
    router = FakeRouter(collections={PLAYLIST: [OK, OK2, "https://example.com/ok/3"]})

    async def scenario() -> None:
        async with harness(router, concurrency=1) as h:
            [parent] = await h.add(PLAYLIST)
            done = await h.finished(parent.id)
            assert done.children_done == 3
            assert router.engine.max_active == 1

    run(scenario())


# --------------------------------------------------------------- remove / clear / progress


def test_remove_running_job_is_not_reinserted(fake_router: FakeRouter) -> None:
    async def scenario() -> None:
        async with harness(fake_router) as h:
            sub = h.bus.subscribe()
            [job] = await h.add(BLOCK)
            await wait_for(lambda: fake_router.engine.active == 1)

            await h.manager.remove(job.id)

            await wait_for(lambda: fake_router.engine.active == 0)
            await asyncio.sleep(0.1)
            assert h.db.get_job(job.id) is None
            events = drain(sub)
            assert ("job_removed", f'{{"id": "{job.id}"}}') in events
            removed_at = events.index(("job_removed", f'{{"id": "{job.id}"}}'))
            assert all(name != "job" for name, _ in events[removed_at + 1 :])

    run(scenario())


def test_remove_child_updates_parent_counts() -> None:
    router = FakeRouter(collections={PLAYLIST: [OK, OK2]})

    async def scenario() -> None:
        async with harness(router) as h:
            [parent] = await h.add(PLAYLIST)
            await h.finished(parent.id)
            first_child = h.db.children(parent.id)[0]

            await h.manager.remove(first_child.id)

            assert h.job(parent.id).children_total == 1

    run(scenario())


def test_clear_finished_removes_only_finished_top_level_jobs(fake_router: FakeRouter) -> None:
    async def scenario() -> None:
        async with harness(fake_router) as h:
            done_a, done_b = await h.add(OK, OK2)
            await h.finished(done_a.id)
            await h.finished(done_b.id)
            [active] = await h.add(BLOCK)
            await wait_for(lambda: fake_router.engine.active == 1)

            removed = await h.manager.clear_finished()

            assert removed == 2
            assert h.db.get_job(done_a.id) is None
            assert h.db.get_job(active.id) is not None
            await h.manager.cancel(active.id)

    run(scenario())


def test_progress_events_are_throttled(fake_router: FakeRouter) -> None:
    async def scenario() -> None:
        async with harness(fake_router) as h:
            sub = h.bus.subscribe()
            started = time.monotonic()
            [job] = await h.add(BLOCK)
            await wait_for(lambda: fake_router.engine.active == 1)
            await asyncio.sleep(0.6)  # the fake reports every ~5 ms (>100 reports)

            live = h.manager.fresh([h.job(job.id)])[0]
            reports = round(live.progress * 1000)
            await h.manager.cancel(job.id)
            await wait_for(lambda: fake_router.engine.active == 0)
            elapsed = time.monotonic() - started

            job_events = [n for n, d in drain(sub) if n == "job" and job.id in d]
            # created, running, 1-2 phase changes, canceled + at most one per 0.25 s
            assert len(job_events) <= 6 + elapsed / PROGRESS_INTERVAL
            assert reports > 3 * len(job_events)  # most reports were throttled away
            assert live.progress > 0.05 and live.speed == 1000.0

    run(scenario())
