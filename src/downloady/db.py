"""SQLite index of jobs and library items.

One connection guarded by a lock (the job manager writes from worker threads). Each row
keeps a few indexed columns plus the full model as JSON, so the models stay the single
source of truth and new fields need no migration.
"""

from __future__ import annotations

import sqlite3
import threading
import uuid
from collections.abc import Iterable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from downloady.models import (
    FINISHED_STATUSES,
    Job,
    JobStatus,
    LibraryFacets,
    LibraryItem,
    MediaKind,
    NewLibraryItem,
    utcnow,
)

SCHEMA_VERSION = 1

_MIGRATIONS: dict[int, Sequence[str]] = {
    1: (
        """CREATE TABLE jobs (
            id TEXT PRIMARY KEY,
            parent_id TEXT,
            position INTEGER NOT NULL DEFAULT 0,
            status TEXT NOT NULL,
            created_at TEXT NOT NULL,
            data TEXT NOT NULL
        )""",
        "CREATE INDEX idx_jobs_parent ON jobs(parent_id, position)",
        "CREATE INDEX idx_jobs_status ON jobs(status)",
        "CREATE INDEX idx_jobs_created ON jobs(created_at)",
        """CREATE TABLE library (
            id TEXT PRIMARY KEY,
            job_id TEXT,
            kind TEXT NOT NULL,
            platform TEXT NOT NULL,
            media_id TEXT,
            title TEXT NOT NULL,
            artist TEXT,
            album TEXT,
            uploader TEXT,
            search TEXT NOT NULL,
            file_path TEXT NOT NULL,
            file_size INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            data TEXT NOT NULL
        )""",
        "CREATE INDEX idx_library_media ON library(platform, media_id)",
        "CREATE INDEX idx_library_kind ON library(kind)",
        "CREATE INDEX idx_library_created ON library(created_at)",
    ),
}

JobFilter = Literal["active", "finished", "all"]
LibrarySort = Literal["newest", "oldest", "title", "artist", "size"]

AUDIO_FAMILY: frozenset[MediaKind] = frozenset({MediaKind.MUSIC, MediaKind.AUDIO})
VIDEO_FAMILY: frozenset[MediaKind] = frozenset({MediaKind.VIDEO})

_SORTS: dict[str, str] = {
    "newest": "created_at DESC, rowid DESC",
    "oldest": "created_at ASC, rowid ASC",
    "title": "title COLLATE NOCASE ASC, rowid ASC",
    "artist": "COALESCE(artist, uploader, '') COLLATE NOCASE ASC, album COLLATE NOCASE ASC, "
    "title COLLATE NOCASE ASC",
    "size": "file_size DESC, rowid DESC",
}
_FINISHED = tuple(s.value for s in FINISHED_STATUSES)


@dataclass(frozen=True)
class LibraryQuery:
    q: str | None = None
    kind: MediaKind | None = None
    platform: str | None = None
    artist: str | None = None
    album: str | None = None
    sort: LibrarySort = "newest"
    limit: int = 60
    offset: int = 0


def escape_like(text: str) -> str:
    """Escape LIKE wildcards so user input is matched literally (ESCAPE '\\')."""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _casefold(value: object) -> str | None:
    return value.casefold() if isinstance(value, str) else None


def _search_text(item: NewLibraryItem) -> str:
    parts = (item.title, item.artist, item.album, item.album_artist, item.uploader)
    return " \n".join(p for p in parts if p).casefold()


def _placeholders(values: Sequence[object]) -> str:
    return ",".join("?" for _ in values)


class Database:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._path = path
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._conn.create_function("casefold", 1, _casefold, deterministic=True)
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA synchronous=NORMAL")
            self._conn.execute("PRAGMA busy_timeout=5000")
        self._migrate()

    @property
    def path(self) -> Path:
        return self._path

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    @contextmanager
    def _tx(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                yield self._conn
            except BaseException:
                self._conn.execute("ROLLBACK")
                raise
            self._conn.execute("COMMIT")

    def _query(self, sql: str, params: Iterable[object] = ()) -> list[sqlite3.Row]:
        with self._lock:
            return list(self._conn.execute(sql, tuple(params)).fetchall())

    def _migrate(self) -> None:
        with self._tx() as conn:
            conn.execute("CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL)")
            row = conn.execute("SELECT MAX(version) AS v FROM schema_version").fetchone()
            current = int(row["v"] or 0)
            for version in sorted(v for v in _MIGRATIONS if v > current):
                for statement in _MIGRATIONS[version]:
                    conn.execute(statement)
                conn.execute("INSERT INTO schema_version(version) VALUES (?)", (version,))

    def schema_version(self) -> int:
        rows = self._query("SELECT MAX(version) AS v FROM schema_version")
        return int(rows[0]["v"] or 0)

    # ------------------------------------------------------------------ jobs

    def insert_job(self, job: Job, *, position: int = 0) -> None:
        with self._tx() as conn:
            conn.execute(
                "INSERT INTO jobs(id, parent_id, position, status, created_at, data)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (
                    job.id,
                    job.parent_id,
                    position,
                    job.status.value,
                    job.created_at.isoformat(),
                    job.model_dump_json(),
                ),
            )

    def insert_jobs(self, jobs: Sequence[Job]) -> None:
        """Insert children in entry order (``position`` = index)."""
        with self._tx() as conn:
            conn.executemany(
                "INSERT INTO jobs(id, parent_id, position, status, created_at, data)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                [
                    (
                        j.id,
                        j.parent_id,
                        i,
                        j.status.value,
                        j.created_at.isoformat(),
                        j.model_dump_json(),
                    )
                    for i, j in enumerate(jobs)
                ],
            )

    def update_job(self, job: Job) -> bool:
        """Overwrite an existing job. Returns False if it was removed meanwhile."""
        with self._tx() as conn:
            cur = conn.execute(
                "UPDATE jobs SET status = ?, data = ? WHERE id = ?",
                (job.status.value, job.model_dump_json(), job.id),
            )
            return cur.rowcount > 0

    def get_job(self, job_id: str) -> Job | None:
        rows = self._query("SELECT data FROM jobs WHERE id = ?", (job_id,))
        return Job.model_validate_json(rows[0]["data"]) if rows else None

    def list_jobs(
        self,
        *,
        status: JobFilter = "all",
        parent_id: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> tuple[list[Job], int]:
        """Top-level jobs newest first; the children of ``parent_id`` in entry order
        (docs/api.md)."""
        where, params = self._job_where(status, parent_id)
        order = "created_at DESC, rowid DESC" if parent_id is None else "rowid ASC"
        total = int(self._query(f"SELECT COUNT(*) AS n FROM jobs WHERE {where}", params)[0]["n"])  # noqa: S608
        rows = self._query(
            f"SELECT data FROM jobs WHERE {where} ORDER BY {order} LIMIT ? OFFSET ?",  # noqa: S608
            [*params, limit, offset],
        )
        return [Job.model_validate_json(r["data"]) for r in rows], total

    @staticmethod
    def _job_where(status: JobFilter, parent_id: str | None) -> tuple[str, list[object]]:
        clauses = ["parent_id IS NULL"] if parent_id is None else ["parent_id = ?"]
        params: list[object] = [] if parent_id is None else [parent_id]
        if status != "all":
            negate = "" if status == "finished" else "NOT "
            clauses.append(f"status {negate}IN ({_placeholders(_FINISHED)})")
            params.extend(_FINISHED)
        return " AND ".join(clauses), params

    def children(self, parent_id: str) -> list[Job]:
        rows = self._query(
            "SELECT data FROM jobs WHERE parent_id = ? ORDER BY position ASC, rowid ASC",
            (parent_id,),
        )
        return [Job.model_validate_json(r["data"]) for r in rows]

    def jobs_with_status(self, statuses: Iterable[JobStatus]) -> list[Job]:
        values = [s.value for s in statuses]
        rows = self._query(
            f"SELECT data FROM jobs WHERE status IN ({_placeholders(values)})"  # noqa: S608
            " ORDER BY created_at ASC, position ASC, rowid ASC",
            values,
        )
        return [Job.model_validate_json(r["data"]) for r in rows]

    def finished_top_level_ids(self) -> list[str]:
        marks = _placeholders(_FINISHED)
        sql = f"SELECT id FROM jobs WHERE parent_id IS NULL AND status IN ({marks})"  # noqa: S608
        rows = self._query(sql, _FINISHED)
        return [str(r["id"]) for r in rows]

    def delete_job(self, job_id: str) -> list[str]:
        """Delete a job and its children. Returns every removed id (parent first)."""
        with self._tx() as conn:
            child_ids = [
                str(r["id"])
                for r in conn.execute("SELECT id FROM jobs WHERE parent_id = ?", (job_id,))
            ]
            cur = conn.execute("DELETE FROM jobs WHERE id = ?", (job_id,))
            conn.execute("DELETE FROM jobs WHERE parent_id = ?", (job_id,))
        return [job_id, *child_ids] if cur.rowcount else child_ids

    # ------------------------------------------------------------------ library

    def insert_item(self, new: NewLibraryItem, *, job_id: str | None = None) -> LibraryItem:
        path = Path(new.file_path)
        try:
            size = path.stat().st_size
        except OSError:
            size = 0
        item = LibraryItem(
            **new.model_dump(),
            id=uuid.uuid4().hex,
            job_id=job_id,
            file_size=size,
            ext=path.suffix.lower().lstrip("."),
            created_at=utcnow(),
        )
        with self._tx() as conn:
            conn.execute(
                "INSERT INTO library(id, job_id, kind, platform, media_id, title, artist, album,"
                " uploader, search, file_path, file_size, created_at, data)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    item.id,
                    job_id,
                    item.kind.value,
                    item.platform,
                    item.media_id,
                    item.title,
                    item.artist,
                    item.album,
                    item.uploader,
                    _search_text(item),
                    item.file_path,
                    item.file_size,
                    item.created_at.isoformat(),
                    item.model_dump_json(),
                ),
            )
        return item

    @staticmethod
    def _to_item(row: sqlite3.Row) -> LibraryItem:
        item = LibraryItem.model_validate_json(row["data"])
        missing = not Path(item.file_path).is_file()
        return item if missing == item.missing else item.model_copy(update={"missing": missing})

    def get_item(self, item_id: str) -> LibraryItem | None:
        rows = self._query("SELECT data FROM library WHERE id = ?", (item_id,))
        return self._to_item(rows[0]) if rows else None

    def delete_item(self, item_id: str) -> bool:
        with self._tx() as conn:
            return conn.execute("DELETE FROM library WHERE id = ?", (item_id,)).rowcount > 0

    def list_items(self, query: LibraryQuery) -> tuple[list[LibraryItem], int]:
        where, params = self._library_where(query)
        order = _SORTS.get(query.sort, _SORTS["newest"])
        total = int(self._query(f"SELECT COUNT(*) AS n FROM library WHERE {where}", params)[0]["n"])  # noqa: S608
        rows = self._query(
            f"SELECT data FROM library WHERE {where} ORDER BY {order} LIMIT ? OFFSET ?",  # noqa: S608
            [*params, query.limit, query.offset],
        )
        return [self._to_item(r) for r in rows], total

    @staticmethod
    def _library_where(query: LibraryQuery) -> tuple[str, list[object]]:
        clauses: list[str] = ["1 = 1"]
        params: list[object] = []
        if query.q and query.q.strip():
            for word in query.q.casefold().split():
                clauses.append("search LIKE ? ESCAPE '\\'")
                params.append(f"%{escape_like(word)}%")
        if query.kind is not None:
            clauses.append("kind = ?")
            params.append(query.kind.value)
        for column, value in (
            ("platform", query.platform),
            ("artist", query.artist),
            ("album", query.album),
        ):
            if value:
                clauses.append(f"casefold({column}) = ?")
                params.append(value.casefold())
        return " AND ".join(clauses), params

    def facets(self) -> LibraryFacets:
        kinds = self._query("SELECT kind, COUNT(*) AS n FROM library GROUP BY kind")
        platforms = self._query("SELECT platform, COUNT(*) AS n FROM library GROUP BY platform")
        totals = self._query("SELECT COUNT(*) AS n, COALESCE(SUM(file_size), 0) AS s FROM library")
        return LibraryFacets(
            kinds={str(r["kind"]): int(r["n"]) for r in kinds},
            platforms={str(r["platform"]): int(r["n"]) for r in platforms},
            total_items=int(totals[0]["n"]),
            total_size=int(totals[0]["s"]),
        )

    def find_existing(
        self, platform: str, media_id: str, kinds: frozenset[MediaKind]
    ) -> LibraryItem | None:
        """Dedupe lookup: an item of the same family whose file still exists."""
        values = [k.value for k in kinds]
        marks = _placeholders(values)
        sql = (
            "SELECT data FROM library WHERE platform = ? AND media_id = ?"  # noqa: S608
            f" AND kind IN ({marks}) ORDER BY created_at DESC"
        )
        rows = self._query(sql, [platform, media_id, *values])
        for row in rows:
            item = self._to_item(row)
            if not item.missing:
                return item
        return None
