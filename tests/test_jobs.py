from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator, Callable, Coroutine
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from downloady.db import Database
from downloady.events import EventBus, Subscription
from downloady.jobs import (
    PROGRESS_INTERVAL,
    JobConflictError,
    JobManager,
    JobNotFoundError,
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
    MediaKind,
    Preset,
)
from downloady.paths import AppPaths, default_download_dir
from downloady.settings_store import SettingsStore
from tests.conftest import FakeEngine, FakeRouter, media_id_for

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
        (Preset.AUTO, MediaKind.IMAGE, None),
        (Preset.AUTO, None, None),
    ],
)
def test_dedupe_family(preset: Preset, kind: MediaKind | None, expected: str | None) -> None:
    family = dedupe_family(Job(id="x", url=OK, preset=preset, kind=kind))
    names = None if family is None else ("audio" if MediaKind.MUSIC in family else "video")
    assert names == expected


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
