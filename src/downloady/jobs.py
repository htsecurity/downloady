"""Job manager: queue, workers, collections, cancel/retry, progress (docs/architecture.md).

Threading model: everything here runs on the event loop except ``Engine.inspect`` /
``Engine.download`` and the indexing of the files they produced (run with
``asyncio.to_thread``; each file is looked up and written in one DB transaction, so two
jobs indexing the same file cannot both add a row) and the progress callback the engines
call from their thread.
The current state of every running job lives in ``self._live`` behind
``self._live_lock``; every state change (loop or thread) takes that lock, writes the DB
and publishes the event while holding it, so writes cannot be reordered and a late
progress report can never overwrite a final status.
"""

from __future__ import annotations

import asyncio
import contextlib
import functools
import logging
import re
import threading
import time
import uuid
from collections import Counter, deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from downloady.db import AUDIO_FAMILY, FILE_FAMILY, IMAGE_FAMILY, VIDEO_FAMILY, Database
from downloady.engines.base import (
    DownloadContext,
    Engine,
    EngineError,
    JobCancelledError,
    ProgressUpdate,
)
from downloady.events import EventBus
from downloady.models import (
    AUDIO_PRESETS,
    FINISHED_STATUSES,
    CreateJobsRequest,
    EntryMeta,
    ErrorCode,
    InspectResult,
    Job,
    JobPhase,
    JobStatus,
    LibraryItem,
    MediaKind,
    NewLibraryItem,
    Preset,
    Settings,
    utcnow,
)
from downloady.organizer import release_claims, write_playlist_m3u
from downloady.settings_store import SettingsStore
from downloady.sources import detect_platform

log = logging.getLogger(__name__)

PROGRESS_INTERVAL = 0.25  # seconds between progress events per job (~4/s)
DB_INTERVAL = 2.0  # seconds between progress DB writes per job
STOP_TIMEOUT = 10.0  # seconds stop() waits for running engines to notice the cancel
TWIN_POLL = 0.2  # seconds between cancel checks while waiting for a twin job
# gallery-dl skips files already on disk, so a gallery always runs again: that is how a
# partial gallery gets finished and a profile picks up new posts.
_GALLERY_ENGINE = "gallery"
_GALLERY_FILE_SUFFIX = re.compile(r":\d+$")  # "<gallery id>:<n>", one row per file
_VIDEO_PRESETS = frozenset({Preset.VIDEO_BEST, Preset.VIDEO_COMPAT})
_DONE_STATUSES = frozenset({JobStatus.COMPLETED, JobStatus.SKIPPED})
_RETRYABLE = frozenset({JobStatus.FAILED, JobStatus.CANCELED})
_PLAYABLE_KINDS = frozenset({MediaKind.MUSIC, MediaKind.AUDIO, MediaKind.VIDEO})
_RESET_FIELDS: dict[str, object] = {
    "status": JobStatus.QUEUED,
    "phase": JobPhase.RESOLVING,
    "progress": 0.0,
    "downloaded_bytes": None,
    "total_bytes": None,
    "speed": None,
    "eta": None,
    "error": None,
    "error_code": None,
    "finished_at": None,
}


class Router(Protocol):
    """What the job manager needs from ``downloady.engines.router.EngineRouter``."""

    def inspect(self, url: str, settings: Settings) -> InspectResult: ...

    def get(self, name: str) -> Engine: ...


MediaKey = tuple[str, str, frozenset[MediaKind]]  # (platform, media_id, dedupe family)


class JobNotFoundError(Exception):
    pass


class JobConflictError(Exception):
    """The action does not apply to the job's current status (HTTP 409)."""


@dataclass
class _Live:
    """Mutable state of one job that is being processed (guarded by ``_live_lock``)."""

    job: Job
    cancel: threading.Event
    last_emit: float = 0.0
    last_db: float = 0.0
    removed: bool = False


def dedupe_family(job: Job) -> frozenset[MediaKind] | None:
    """Which library kinds count as "already downloaded" for this job (None = no dedupe)."""
    if job.kind == MediaKind.IMAGE:  # gallery/direct: presets do not apply
        return IMAGE_FAMILY
    if job.kind == MediaKind.FILE:
        return FILE_FAMILY
    if job.kind == MediaKind.MUSIC or job.preset in AUDIO_PRESETS:
        return AUDIO_FAMILY
    if job.preset in _VIDEO_PRESETS:
        return VIDEO_FAMILY
    if job.kind == MediaKind.AUDIO:
        return AUDIO_FAMILY
    if job.kind == MediaKind.VIDEO:
        return VIDEO_FAMILY
    return None


def media_key(job: Job, media_id: str | None) -> MediaKey | None:
    """What makes two jobs "the same download" (None = cannot tell)."""
    family = dedupe_family(job)
    if not media_id or family is None:
        return None
    return (job.platform, media_id, family)


def _gallery_base(media_id: str | None) -> str | None:
    return _GALLERY_FILE_SUFFIX.sub("", media_id) if media_id else None


def _same_media(known: LibraryItem, new: NewLibraryItem, *, gallery: bool) -> bool:
    """Whether a row describes the media just downloaded, so it keeps its media id: any
    file of the same gallery counts, and for a gallery job any file the same URL gave
    (a profile's gallery id is its first post's, which changes when a post is added)."""
    if known.platform != new.platform:
        return False
    if gallery and known.source_url == new.source_url:
        return True
    return _gallery_base(known.media_id) == _gallery_base(new.media_id)


def remove_unused_thumbnail(db: Database, item: LibraryItem, thumbs_dir: Path) -> None:
    """Delete ``item``'s local thumbnail once no row shows it any more: only inside the
    app's thumbs folder. Best effort: a leftover thumbnail is harmless."""
    if not item.thumbnail_path or db.thumbnail_shared(item):
        return
    path = Path(item.thumbnail_path).resolve()
    if not path.is_relative_to(thumbs_dir.resolve()) or not path.is_file():
        return
    try:
        path.unlink()
    except OSError as exc:
        log.warning("Could not remove thumbnail %s: %s", path, exc)


def _progress_changes(update: ProgressUpdate) -> dict[str, object]:
    changes: dict[str, object] = {
        name: getattr(update, name)
        for name in (
            "phase",
            "downloaded_bytes",
            "total_bytes",
            "speed",
            "eta",
            "title",
            "thumbnail",
            "matched_url",
        )
        if getattr(update, name) is not None
    }
    if update.progress is not None:
        changes["progress"] = min(1.0, max(0.0, float(update.progress)))
    return changes


class JobManager:
    def __init__(
        self,
        db: Database,
        settings_store: SettingsStore,
        router: Router,
        events: EventBus,
        thumbs_dir: Path,
        *,
        progress_interval: float = PROGRESS_INTERVAL,
        db_interval: float = DB_INTERVAL,
        stop_timeout: float = STOP_TIMEOUT,
    ) -> None:
        self._db = db
        self._settings_store = settings_store
        self._router = router
        self._events = events
        self._thumbs_dir = thumbs_dir
        self._progress_interval = progress_interval
        self._db_interval = db_interval
        self._stop_timeout = stop_timeout
        self._pending: deque[str] = deque()
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._live: dict[str, _Live] = {}
        self._live_lock = threading.RLock()
        self._wakeup = asyncio.Event()
        self._parent_lock = asyncio.Lock()
        # Media being downloaded right now -> set when that job ends. Event loop only.
        self._busy_media: dict[MediaKey, asyncio.Event] = {}
        self._dispatcher: asyncio.Task[None] | None = None
        self._stopping = False

    # ------------------------------------------------------------------ lifecycle

    async def start(self, *, resume: bool = True) -> None:
        """Start dispatching. ``resume`` re-queues jobs left queued/running by a previous run
        (the CLI passes False so it never picks up the server's queue)."""
        self._events.bind(asyncio.get_running_loop())
        self._stopping = False
        if resume:
            await self._recover()
        self._dispatcher = asyncio.create_task(self._dispatch(), name="downloady-dispatcher")

    async def stop(self) -> None:
        """Cancel running jobs; they are left ``queued`` for the next start."""
        self._stopping = True
        with self._live_lock:
            for live in self._live.values():
                live.cancel.set()
        tasks = list(self._tasks.values())
        if tasks:
            _done, still_running = await asyncio.wait(tasks, timeout=self._stop_timeout)
            for task in still_running:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
        if self._dispatcher is not None:
            self._dispatcher.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._dispatcher
            self._dispatcher = None

    def notify_settings_changed(self) -> None:
        """Concurrency is re-read on every dispatch; wake the dispatcher to apply it now."""
        self._wakeup.set()

    @property
    def running_count(self) -> int:
        return len(self._tasks)

    @property
    def pending_count(self) -> int:
        return len(self._pending)

    # ------------------------------------------------------------------ dispatching

    def _concurrency(self) -> int:
        return self._settings_store.get().concurrency

    def _enqueue(self, job_id: str) -> None:
        if job_id not in self._pending:
            self._pending.append(job_id)
        self._wakeup.set()

    def _next_ready(self) -> str | None:
        for job_id in self._pending:
            if job_id not in self._tasks:
                self._pending.remove(job_id)
                return job_id
        return None

    async def _dispatch(self) -> None:
        while True:
            await self._wakeup.wait()
            self._wakeup.clear()
            while not self._stopping and len(self._tasks) < self._concurrency():
                job_id = self._next_ready()
                if job_id is None:
                    break
                task = asyncio.create_task(self._process(job_id), name=f"job-{job_id}")
                self._tasks[job_id] = task
                task.add_done_callback(functools.partial(self._task_done, job_id))

    def _task_done(self, job_id: str, _task: asyncio.Task[None]) -> None:
        self._tasks.pop(job_id, None)
        self._wakeup.set()

    # ------------------------------------------------------------------ state changes

    def _current(self, job_id: str) -> Job | None:
        with self._live_lock:
            live = self._live.get(job_id)
            if live is not None:
                return None if live.removed else live.job
            return self._db.get_job(job_id)

    def _change(self, job_id: str, **changes: object) -> Job | None:
        return self._update(job_id, changes)

    def _update(
        self,
        job_id: str,
        changes: Mapping[str, object],
        only_if: frozenset[JobStatus] | None = None,
    ) -> Job | None:
        """Apply ``changes`` (DB + event). Returns None if the job is gone or not in ``only_if``."""
        with self._live_lock:
            live = self._live.get(job_id)
            base = live.job if live is not None else self._db.get_job(job_id)
            if base is None or (live is not None and live.removed):
                return None
            if only_if is not None and base.status not in only_if:
                return None
            job = base.model_copy(update={**changes, "updated_at": utcnow()})
            if not self._db.update_job(job):
                return None
            if live is not None:
                live.job = job
                live.last_db = live.last_emit = time.monotonic()
            self._events.publish("job", job)
            return job

    def _finish(self, job_id: str, status: JobStatus, **changes: object) -> Job | None:
        final = {
            "status": status,
            "phase": JobPhase.DONE,
            "speed": None,
            "eta": None,
            "finished_at": utcnow(),
            **changes,
        }
        return self._update(job_id, final, frozenset({JobStatus.RUNNING}))

    def _fail(self, job_id: str, code: ErrorCode, message: str) -> Job | None:
        return self._finish(job_id, JobStatus.FAILED, error_code=code, error=message[:500])

    def _on_progress(self, job_id: str, update: ProgressUpdate) -> None:
        """Called from engine threads. Throttles events and DB writes."""
        changes = _progress_changes(update)
        now = time.monotonic()
        with self._live_lock:
            live = self._live.get(job_id)
            if live is None or live.removed or live.job.status != JobStatus.RUNNING:
                return
            phase_changed = update.phase is not None and update.phase != live.job.phase
            job = live.job.model_copy(update={**changes, "updated_at": utcnow()})
            live.job = job
            if phase_changed or now - live.last_db >= self._db_interval:
                live.last_db = now
                if not self._db.update_job(job):
                    live.removed = True
                    return
            if phase_changed or now - live.last_emit >= self._progress_interval:
                live.last_emit = now
                self._events.publish("job", job)

    def _reporter(self, job_id: str) -> Callable[[ProgressUpdate], None]:
        def report(update: ProgressUpdate) -> None:
            try:
                self._on_progress(job_id, update)
            except Exception:
                log.exception("Progress report for job %s failed", job_id)

        return report

    # ------------------------------------------------------------------ processing

    async def _process(self, job_id: str) -> None:
        job = self._db.get_job(job_id)
        if job is None or job.status != JobStatus.QUEUED:
            return
        cancel = threading.Event()
        with self._live_lock:
            self._live[job_id] = _Live(job=job, cancel=cancel)
        try:
            running = self._change(job_id, status=JobStatus.RUNNING, phase=JobPhase.RESOLVING)
            if running is not None:
                await self._run(running, cancel)
        except asyncio.CancelledError:
            self._requeue(job_id)
            raise
        except JobCancelledError:
            self._on_cancelled(job_id)
        except EngineError as exc:
            self._fail(job_id, exc.code, exc.message)
        except Exception as exc:
            log.exception("Job %s failed unexpectedly", job_id)
            self._fail(job_id, ErrorCode.UNKNOWN, f"{type(exc).__name__}: {exc}")
        finally:
            with self._live_lock:
                self._live.pop(job_id, None)
            release_claims(job_id)
            self._ensure_not_running(job_id)
        if job.parent_id is not None:
            await self._refresh_parent(job.parent_id)

    def _on_cancelled(self, job_id: str) -> None:
        if self._stopping:
            self._requeue(job_id)
            return
        self._finish(
            job_id,
            JobStatus.CANCELED,
            error_code=ErrorCode.CANCELED,
            error="Canceled by the user",
        )

    def _requeue(self, job_id: str) -> None:
        """Shutdown: leave the job queued for the next start."""
        self._update(job_id, _RESET_FIELDS, frozenset({JobStatus.RUNNING}))

    def _ensure_not_running(self, job_id: str) -> None:
        job = self._db.get_job(job_id)
        if job is None or job.status != JobStatus.RUNNING:
            return
        if job.is_collection and job.phase == JobPhase.WAITING_CHILDREN:
            return
        log.error("Job %s ended without a final status; marking it failed", job_id)
        self._fail(job_id, ErrorCode.UNKNOWN, "Job ended without a result")

    async def _run(self, job: Job, cancel: threading.Event) -> None:
        settings = self._settings_store.get()
        playlist_title: str | None = None
        if job.parent_id is None:
            result = await asyncio.to_thread(self._router.inspect, job.url, settings)
            if cancel.is_set():
                raise JobCancelledError
            if result.is_collection:
                await self._expand(job, result)
                return
            updated = self._apply_inspect(job, result)
            if updated is None:  # removed or canceled meanwhile
                return
            job = updated
            media_id = result.media_id
        else:
            media_id = job.entry.media_id if job.entry else None
            parent = self._db.get_job(job.parent_id)
            playlist_title = parent.title if parent else None
        key = media_key(job, media_id)
        await self._take_media(key, cancel)
        try:
            existing = self._find_duplicate(job, media_id, settings)
            if existing is not None:
                self._finish(
                    job.id,
                    JobStatus.SKIPPED,
                    progress=1.0,
                    library_item_ids=[existing.id],
                    title=job.title or existing.title,
                )
                return
            await self._download(job, cancel, settings, playlist_title)
        finally:
            self._free_media(key)

    async def _take_media(self, key: MediaKey | None, cancel: threading.Event) -> None:
        """One job per media at a time: a twin (same video in two playlists, the same URL
        sent twice) waits here until the first one ends, then re-checks the library.
        Check and take happen without an ``await`` in between (event loop only)."""
        if key is None:
            return
        while (busy := self._busy_media.get(key)) is not None:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(busy.wait(), TWIN_POLL)
            if cancel.is_set():
                raise JobCancelledError
        self._busy_media[key] = asyncio.Event()

    def _free_media(self, key: MediaKey | None) -> None:
        busy = self._busy_media.pop(key, None) if key is not None else None
        if busy is not None:
            busy.set()

    def _apply_inspect(self, job: Job, result: InspectResult) -> Job | None:
        return self._change(
            job.id,
            engine=result.engine,
            platform=result.platform,
            kind=result.kind,
            title=result.title or job.title,
            thumbnail=result.thumbnail or job.thumbnail,
            truncated=result.truncated,
        )

    def _find_duplicate(
        self, job: Job, media_id: str | None, settings: Settings
    ) -> LibraryItem | None:
        if not settings.skip_existing or not media_id or job.engine == _GALLERY_ENGINE:
            return None
        family = dedupe_family(job)
        if family is None:
            return None
        return self._db.find_existing(job.platform, media_id, family)

    async def _download(
        self, job: Job, cancel: threading.Event, settings: Settings, playlist_title: str | None
    ) -> None:
        if not job.engine:
            raise EngineError(ErrorCode.UNKNOWN, "No engine was selected for this job")
        engine = self._router.get(job.engine)
        ctx = DownloadContext(
            job_id=job.id,
            url=job.url,
            preset=job.preset,
            options=job.options,
            settings=settings,
            thumbs_dir=self._thumbs_dir,
            report=self._reporter(job.id),
            cancel_event=cancel,
            entry=job.entry,
            playlist_title=playlist_title,
        )
        new_items = await asyncio.to_thread(engine.download, ctx)
        if not new_items:
            raise EngineError(ErrorCode.UNKNOWN, "The engine finished without producing a file")
        # Indexing stats files and looks rows up by path: keep it off the event loop.
        gallery = job.engine == _GALLERY_ENGINE
        items = await asyncio.to_thread(self._index_all, job.id, new_items, gallery=gallery)
        self._complete(job.id, items)

    def _index_all(
        self, job_id: str, new_items: Sequence[NewLibraryItem], *, gallery: bool
    ) -> list[LibraryItem]:
        return [self._index(new, job_id, gallery=gallery) for new in new_items]

    def _complete(self, job_id: str, items: Sequence[LibraryItem]) -> None:
        current = self._current(job_id)
        size = sum(item.file_size for item in items)
        completed: dict[str, object] = {
            "status": JobStatus.COMPLETED,
            "phase": JobPhase.DONE,
            "progress": 1.0,
            "speed": None,
            "eta": None,
            "error": None,
            "error_code": None,
            "library_item_ids": [item.id for item in items],
            "title": (current.title if current else None) or items[0].title,
            "kind": items[0].kind,
            "finished_at": utcnow(),
        }
        if size > 0:  # the final file(s), not the last stream the engine reported
            completed["total_bytes"] = completed["downloaded_bytes"] = size
        self._update(job_id, completed, frozenset({JobStatus.RUNNING, JobStatus.CANCELED}))

    def _index(self, new: NewLibraryItem, job_id: str, *, gallery: bool) -> LibraryItem:
        """Library row for a produced file (runs in a thread). The file at that path is now
        described by this download, so no row naming it keeps old data. A row already
        naming it (gallery-dl reports files it skipped, under whatever gallery id this run
        has; or the file was deleted and downloaded again, maybe as other media) is
        rewritten and keeps its id and date, so job links to it still work; extra rows
        for the file are dropped (``Database.index_file``)."""
        same_media = functools.partial(_same_media, new=new, gallery=gallery)
        indexed = self._db.index_file(new, job_id=job_id, same_media=same_media)
        item = indexed.item
        for gone in indexed.removed:
            self._events.publish("library", {"action": "removed", "item": gone})
        action = "added" if indexed.refreshed is None else "updated"
        self._events.publish("library", {"action": action, "item": item})
        stale = [*indexed.removed, *([indexed.refreshed] if indexed.refreshed else [])]
        for old in stale:
            if old.thumbnail_path != item.thumbnail_path:
                remove_unused_thumbnail(self._db, old, self._thumbs_dir)
        return item

    # ------------------------------------------------------------------ collections

    async def _expand(self, parent: Job, result: InspectResult) -> None:
        children = [self._child_job(parent, result, entry) for entry in result.entries]
        updated = self._change(
            parent.id,
            is_collection=True,
            collection_type=result.collection_type,
            engine=result.engine,
            platform=result.platform,
            kind=result.kind,
            title=result.title or parent.title,
            thumbnail=result.thumbnail or parent.thumbnail,
            truncated=result.truncated,
            children_total=len(children),
            children_done=0,
            children_failed=0,
            phase=JobPhase.WAITING_CHILDREN,
        )
        if updated is None:
            return
        if not children:
            raise EngineError(ErrorCode.UNAVAILABLE, "The collection has no downloadable items")
        self._db.insert_jobs(children)
        for child in children:
            self._events.publish("job", child)
            self._enqueue(child.id)

    @staticmethod
    def _child_job(parent: Job, result: InspectResult, entry: EntryMeta) -> Job:
        platform, _name = detect_platform(entry.url)
        if platform == "generic":
            platform = result.platform
        return Job(
            id=uuid.uuid4().hex,
            parent_id=parent.id,
            url=entry.url,
            platform=platform,
            engine=result.engine,
            preset=parent.preset,
            options=parent.options,
            title=entry.title,
            thumbnail=entry.thumbnail,
            kind=result.kind,
            entry=entry,
        )

    async def _refresh_parent(self, parent_id: str) -> None:
        """Recount children; finish the parent when every child has finished."""
        async with self._parent_lock:
            parent = self._current(parent_id)
            if parent is None:
                return
            children = self._db.children(parent_id)
            done = sum(c.status in _DONE_STATUSES for c in children)
            failed = sum(c.status in _RETRYABLE for c in children)
            counts: dict[str, object] = {
                "children_total": len(children),
                "children_done": done,
                "children_failed": failed,
                "progress": (done + failed) / len(children) if children else 0.0,
            }
            all_finished = all(c.status in FINISHED_STATUSES for c in children)
            if parent.status != JobStatus.RUNNING or not all_finished or not children:
                self._update(parent_id, counts)
                return
            if done:
                await self._write_m3u(parent, children)
                self._finish(parent_id, JobStatus.COMPLETED, **counts, error=None, error_code=None)
                return
            codes = Counter(c.error_code or ErrorCode.UNKNOWN for c in children)
            code = codes.most_common(1)[0][0]
            self._finish(
                parent_id, JobStatus.FAILED, **counts, error_code=code, error="No item succeeded"
            )

    async def _write_m3u(self, parent: Job, children: Sequence[Job]) -> None:
        """Write ``Playlists/<title>.m3u8`` for any collection of playable media (music,
        audio or video), in entry order. Images and plain files are left out."""
        settings = self._settings_store.get()
        if not settings.playlist_m3u:
            return
        files: list[str] = []
        for child in children:
            for item_id in child.library_item_ids:
                item = self._db.get_item(item_id)
                if item is not None and item.kind in _PLAYABLE_KINDS:
                    files.append(item.file_path)
        title = parent.title or "Playlist"
        try:
            path = await asyncio.to_thread(write_playlist_m3u, settings, title, files)
        except (OSError, EngineError):
            log.warning("Could not write the playlist file for %s", title, exc_info=True)
            return
        if path:
            log.info("Wrote playlist %s", path)

    # ------------------------------------------------------------------ recovery

    async def _recover(self) -> None:
        """Re-queue jobs a previous run left queued/running."""
        parents: list[str] = []
        for job in self._db.jobs_with_status({JobStatus.QUEUED, JobStatus.RUNNING}):
            if job.is_collection and job.children_total > 0 and self._db.children(job.id):
                self._change(job.id, status=JobStatus.RUNNING, phase=JobPhase.WAITING_CHILDREN)
                parents.append(job.id)
                continue
            if job.status == JobStatus.RUNNING:
                reset = {**_RESET_FIELDS, "is_collection": False, "children_total": 0}
                self._update(job.id, reset if job.parent_id is None else _RESET_FIELDS)
            self._enqueue(job.id)
        for parent_id in parents:
            await self._refresh_parent(parent_id)

    # ------------------------------------------------------------------ public API

    async def create_jobs(self, req: CreateJobsRequest) -> list[Job]:
        preset = req.preset or self._settings_store.get().default_preset
        jobs = [
            Job(
                id=uuid.uuid4().hex,
                url=url,
                platform=detect_platform(url)[0],
                preset=preset,
                options=req.options,
            )
            for url in req.urls
        ]
        for job in jobs:
            self._db.insert_job(job)
            self._events.publish("job", job)
            self._enqueue(job.id)
        return jobs

    def get(self, job_id: str) -> Job:
        job = self._current(job_id)
        if job is None:
            raise JobNotFoundError(job_id)
        return job

    def fresh(self, jobs: Sequence[Job]) -> list[Job]:
        """Replace DB rows by the in-memory state of running jobs (fresher progress)."""
        with self._live_lock:
            return [self._live[j.id].job if j.id in self._live else j for j in jobs]

    async def cancel(self, job_id: str) -> Job:
        job = self.get(job_id)
        if job.status in FINISHED_STATUSES:
            raise JobConflictError("job_finished")
        if job.is_collection:
            for child in self._db.children(job_id):
                if child.status not in FINISHED_STATUSES:
                    self._cancel_one(child.id)
        self._cancel_one(job_id)
        # A queued job never reaches _process, so recount here: otherwise a parent whose
        # last open child was canceled while queued would wait forever.
        if job.parent_id is not None:
            await self._refresh_parent(job.parent_id)
        elif job.is_collection:
            await self._refresh_parent(job_id)
        return self.get(job_id)

    def _cancel_one(self, job_id: str) -> Job | None:
        with self._live_lock:
            live = self._live.get(job_id)
            if live is not None:
                live.cancel.set()
        if job_id in self._pending:
            self._pending.remove(job_id)
        canceled: dict[str, object] = {
            "status": JobStatus.CANCELED,
            "phase": JobPhase.DONE,
            "speed": None,
            "eta": None,
            "error_code": ErrorCode.CANCELED,
            "error": "Canceled by the user",
            "finished_at": utcnow(),
        }
        return self._update(job_id, canceled, frozenset({JobStatus.QUEUED, JobStatus.RUNNING}))

    async def retry(self, job_id: str) -> Job:
        job = self.get(job_id)
        if job.is_collection:
            return await self._retry_collection(job)
        if job.status not in _RETRYABLE:
            raise JobConflictError("job_not_retryable")
        self._update(job_id, _RESET_FIELDS)
        if job.parent_id is not None:
            self._reopen_parent(job.parent_id)
            await self._refresh_parent(job.parent_id)
        self._enqueue(job_id)
        return self.get(job_id)

    async def _retry_collection(self, parent: Job) -> Job:
        failed = [c for c in self._db.children(parent.id) if c.status in _RETRYABLE]
        if not failed:
            raise JobConflictError("job_not_retryable")
        for child in failed:
            self._update(child.id, _RESET_FIELDS)
        self._reopen_parent(parent.id)
        for child in failed:
            self._enqueue(child.id)
        await self._refresh_parent(parent.id)
        return self.get(parent.id)

    def _reopen_parent(self, parent_id: str) -> None:
        self._change(
            parent_id,
            status=JobStatus.RUNNING,
            phase=JobPhase.WAITING_CHILDREN,
            error=None,
            error_code=None,
            finished_at=None,
        )

    async def remove(self, job_id: str) -> None:
        job = self.get(job_id)
        ids = [job_id, *(c.id for c in self._db.children(job_id))]
        with self._live_lock:
            for target in ids:
                live = self._live.get(target)
                if live is not None:
                    live.cancel.set()
                    live.removed = True
            removed = self._db.delete_job(job_id)
        for target in ids:
            if target in self._pending:
                self._pending.remove(target)
        for target in removed:
            self._events.publish("job_removed", {"id": target})
        if job.parent_id is not None:
            await self._refresh_parent(job.parent_id)

    async def clear_finished(self) -> int:
        top_level = self._db.finished_top_level_ids()
        for job_id in top_level:
            for target in self._db.delete_job(job_id):
                self._events.publish("job_removed", {"id": target})
        return len(top_level)
