from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path

import pytest

from downloady.db import AUDIO_FAMILY, VIDEO_FAMILY, Database, LibraryQuery, escape_like
from downloady.models import Job, JobStatus, MediaKind, NewLibraryItem, utcnow


@pytest.fixture
def db(tmp_path: Path) -> Iterator[Database]:
    database = Database(tmp_path / "data" / "test.db")
    yield database
    database.close()


def new_item(tmp_path: Path, name: str, **fields: object) -> NewLibraryItem:
    path = tmp_path / "lib" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * int(str(fields.pop("size", 10))))
    base: dict[str, object] = {
        "kind": MediaKind.VIDEO,
        "file_path": str(path),
        "title": name,
        "platform": "archive",
        "source_url": f"https://archive.org/details/{name}",
    }
    return NewLibraryItem.model_validate({**base, **fields})


# --------------------------------------------------------------------------- schema


def test_schema_is_created_with_wal(db: Database) -> None:
    assert db.schema_version() == 1
    conn = sqlite3.connect(db.path)
    try:
        mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
        indexes = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index'")}
    finally:
        conn.close()
    assert mode == "wal"
    assert "idx_library_media" in indexes


def test_reopening_does_not_rerun_migrations(tmp_path: Path) -> None:
    first = Database(tmp_path / "x.db")
    first.close()

    second = Database(tmp_path / "x.db")

    assert second.schema_version() == 1
    second.close()


# --------------------------------------------------------------------------- jobs


def test_job_round_trip_and_update(db: Database) -> None:
    job = Job(id="a", url="https://example.com/v")
    db.insert_job(job)

    assert db.update_job(job.model_copy(update={"status": JobStatus.COMPLETED}))
    stored = db.get_job("a")

    assert stored is not None and stored.status == JobStatus.COMPLETED
    assert db.get_job("missing") is None


def test_update_of_removed_job_returns_false(db: Database) -> None:
    assert not db.update_job(Job(id="ghost", url="https://example.com/v"))
    assert db.get_job("ghost") is None


def test_list_jobs_filters_and_orders(db: Database) -> None:
    now = utcnow()
    old = Job(id="old", url="https://e.com/1", created_at=now - timedelta(minutes=5))
    new = Job(id="new", url="https://e.com/2", created_at=now, status=JobStatus.FAILED)
    db.insert_job(old)
    db.insert_job(new)
    db.insert_jobs([Job(id=f"c{i}", parent_id="new", url=f"https://e.com/c{i}") for i in range(3)])

    top, total = db.list_jobs()
    active, _ = db.list_jobs(status="active")
    finished, _ = db.list_jobs(status="finished")
    children, child_total = db.list_jobs(parent_id="new", limit=2, offset=1)

    assert [j.id for j in top] == ["new", "old"] and total == 2
    assert [j.id for j in active] == ["old"]
    assert [j.id for j in finished] == ["new"]
    assert [j.id for j in children] == ["c1", "c2"] and child_total == 3  # entry order
    assert [j.id for j in db.children("new")] == ["c0", "c1", "c2"]  # entry order


def test_delete_job_removes_children(db: Database) -> None:
    db.insert_job(Job(id="p", url="https://e.com/p"))
    db.insert_jobs([Job(id="c", parent_id="p", url="https://e.com/c")])

    removed = db.delete_job("p")

    assert removed == ["p", "c"]
    assert db.children("p") == []


def test_jobs_with_status_and_finished_ids(db: Database) -> None:
    db.insert_job(Job(id="q", url="https://e.com/q"))
    db.insert_job(Job(id="d", url="https://e.com/d", status=JobStatus.SKIPPED))

    assert [j.id for j in db.jobs_with_status({JobStatus.QUEUED})] == ["q"]
    assert db.finished_top_level_ids() == ["d"]


# --------------------------------------------------------------------------- library


def test_insert_item_fills_size_ext_and_missing(db: Database, tmp_path: Path) -> None:
    item = db.insert_item(new_item(tmp_path, "Clip.MP4", size=42), job_id="j1")

    assert (item.file_size, item.ext, item.job_id) == (42, "mp4", "j1")
    Path(item.file_path).unlink()
    reloaded = db.get_item(item.id)
    assert reloaded is not None and reloaded.missing


def test_search_is_case_insensitive_unicode_and_escapes_wildcards(
    db: Database, tmp_path: Path
) -> None:
    db.insert_item(new_item(tmp_path, "a.mp4", title="Canción del Ámbar", artist="Señora Synth"))
    db.insert_item(new_item(tmp_path, "b.mp4", title="100% Synthetic_Mix"))
    db.insert_item(new_item(tmp_path, "c.mp4", title="1000 Synthetic Mix"))

    def titles(q: str) -> set[str]:
        return {i.title for i in db.list_items(LibraryQuery(q=q))[0]}

    assert titles("ÁMBAR") == {"Canción del Ámbar"}
    assert titles("señora") == {"Canción del Ámbar"}
    assert titles("100%") == {"100% Synthetic_Mix"}
    assert titles("c_mix") == {"100% Synthetic_Mix"}
    assert titles("synthetic mix") == {"100% Synthetic_Mix", "1000 Synthetic Mix"}


def test_filters_sort_and_pagination(db: Database, tmp_path: Path) -> None:
    db.insert_item(
        new_item(tmp_path, "b.opus", title="Beta", kind=MediaKind.MUSIC, artist="Zed", size=5)
    )
    db.insert_item(
        new_item(
            tmp_path,
            "a.opus",
            title="alpha",
            kind=MediaKind.MUSIC,
            artist="Amy",
            album="One",
            size=50,
        )
    )
    db.insert_item(new_item(tmp_path, "v.mp4", title="Video", platform="dailymotion", size=500))

    music, total = db.list_items(LibraryQuery(kind=MediaKind.MUSIC, sort="title"))
    by_size, _ = db.list_items(LibraryQuery(sort="size", limit=1))
    by_artist, _ = db.list_items(LibraryQuery(kind=MediaKind.MUSIC, sort="artist"))
    oldest, _ = db.list_items(LibraryQuery(sort="oldest", offset=1, limit=1))
    platform, _ = db.list_items(LibraryQuery(platform="DailyMotion"))
    album, _ = db.list_items(LibraryQuery(artist="amy", album="one"))

    assert [i.title for i in music] == ["alpha", "Beta"] and total == 2
    assert [i.title for i in by_size] == ["Video"]
    assert [i.artist for i in by_artist] == ["Amy", "Zed"]
    assert [i.title for i in oldest] == ["alpha"]
    assert [i.title for i in platform] == ["Video"]
    assert [i.title for i in album] == ["alpha"]


def test_facets(db: Database, tmp_path: Path) -> None:
    db.insert_item(new_item(tmp_path, "a.mp4", size=10))
    db.insert_item(
        new_item(tmp_path, "b.opus", kind=MediaKind.MUSIC, platform="soundcloud", size=5)
    )

    facets = db.facets()

    assert facets.kinds == {"video": 1, "music": 1}
    assert facets.platforms == {"archive": 1, "soundcloud": 1}
    assert (facets.total_items, facets.total_size) == (2, 15)


def test_find_existing_respects_family_and_missing(db: Database, tmp_path: Path) -> None:
    video = db.insert_item(new_item(tmp_path, "v.mp4", media_id="m1"))
    audio = db.insert_item(new_item(tmp_path, "a.m4a", media_id="m1", kind=MediaKind.AUDIO))

    found_video = db.find_existing("archive", "m1", VIDEO_FAMILY)
    found_audio = db.find_existing("archive", "m1", AUDIO_FAMILY)
    Path(video.file_path).unlink()

    assert found_video is not None and found_video.id == video.id
    assert found_audio is not None and found_audio.id == audio.id
    assert db.find_existing("archive", "m1", VIDEO_FAMILY) is None
    assert db.find_existing("youtube", "m1", AUDIO_FAMILY) is None


def test_delete_item(db: Database, tmp_path: Path) -> None:
    item = db.insert_item(new_item(tmp_path, "a.mp4"))

    assert db.delete_item(item.id)
    assert not db.delete_item(item.id)
    assert db.get_item(item.id) is None


def test_insert_item_for_missing_file_has_zero_size(db: Database, tmp_path: Path) -> None:
    item = new_item(tmp_path, "gone.mp4")
    Path(item.file_path).unlink()

    stored = db.insert_item(item)

    assert stored.file_size == 0 and stored.missing is False
    reloaded = db.get_item(stored.id)
    assert reloaded is not None and reloaded.missing


def test_escape_like() -> None:
    assert escape_like(r"50%_off\x") == r"50\%\_off\\x"
