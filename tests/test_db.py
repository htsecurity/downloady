from __future__ import annotations

import sqlite3
from collections.abc import Callable, Iterator
from datetime import timedelta
from pathlib import Path

import pytest

from downloady import db as db_module
from downloady.db import (
    AUDIO_FAMILY,
    IMAGE_FAMILY,
    VIDEO_FAMILY,
    Database,
    LibraryQuery,
    escape_like,
)
from downloady.models import Job, JobStatus, LibraryItem, MediaKind, NewLibraryItem, utcnow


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
    assert db.schema_version() == 3
    conn = sqlite3.connect(db.path)
    try:
        mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
        indexes = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index'")}
    finally:
        conn.close()
    assert mode == "wal"
    assert {"idx_library_media", "idx_library_path", "idx_library_path_nocase"} <= indexes


def test_reopening_does_not_rerun_migrations(tmp_path: Path) -> None:
    first = Database(tmp_path / "x.db")
    first.close()

    second = Database(tmp_path / "x.db")

    assert second.schema_version() == 3
    second.close()


def test_a_version_1_database_gets_the_file_path_indexes(tmp_path: Path) -> None:
    # Arrange: a database as version 1 left it (no path index, version 1 recorded).
    Database(tmp_path / "old.db").close()
    conn = sqlite3.connect(tmp_path / "old.db")
    conn.execute("DROP INDEX idx_library_path")
    conn.execute("DROP INDEX idx_library_path_nocase")
    conn.execute("DELETE FROM schema_version WHERE version > 1")
    conn.commit()
    conn.close()

    # Act
    upgraded = Database(tmp_path / "old.db")

    # Assert
    assert upgraded.schema_version() == 3
    upgraded.close()
    conn = sqlite3.connect(tmp_path / "old.db")
    try:
        names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index'")}
    finally:
        conn.close()
    assert {"idx_library_path", "idx_library_path_nocase"} <= names


@pytest.mark.parametrize(
    ("sql", "params", "index"),
    [
        (db_module._ROWS_FOR_PATH, ("/x",), "idx_library_path_nocase"),
        (db_module._FILE_SHARED, ("/x", "id"), "idx_library_path"),
    ],
)
def test_path_lookups_use_an_index(
    db: Database, sql: str, params: tuple[str, ...], index: str
) -> None:
    conn = sqlite3.connect(db.path)
    try:
        plan = " ".join(str(r[3]) for r in conn.execute(f"EXPLAIN QUERY PLAN {sql}", params))
    finally:
        conn.close()
    assert f"USING INDEX {index} " in plan or f"USING COVERING INDEX {index} " in plan, plan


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


def test_find_existing_does_not_match_gallery_rows_by_prefix(db: Database, tmp_path: Path) -> None:
    # A gallery's "<id>:<n>" rows say nothing about the whole gallery (or a profile whose
    # first post has that id): galleries always run again.
    db.insert_item(new_item(tmp_path, "g_1.jpg", media_id="g:1", kind=MediaKind.IMAGE))

    assert db.find_existing("archive", "g", IMAGE_FAMILY) is None
    assert db.find_existing("archive", "g:1", IMAGE_FAMILY) is not None


def _same_url(new: NewLibraryItem) -> Callable[[LibraryItem], bool]:
    return lambda known: known.source_url == new.source_url


def test_index_file_inserts_a_row_for_a_new_path(db: Database, tmp_path: Path) -> None:
    new = new_item(tmp_path, "a.mp4", media_id="m1")

    indexed = db.index_file(new, job_id="j1", same_media=_same_url(new))

    assert (indexed.refreshed, indexed.removed) == (None, ())
    assert db.get_item(indexed.item.id) == indexed.item
    assert indexed.item.job_id == "j1"


def test_index_file_refreshes_the_same_media_and_keeps_id_date_and_media_id(
    db: Database, tmp_path: Path
) -> None:
    old = db.insert_item(new_item(tmp_path, "a.mp4", media_id="g:1", size=10), job_id="j1")
    newer = new_item(tmp_path, "a.mp4", media_id="g:2", title="Fresh", vcodec="av01", size=99)

    indexed = db.index_file(newer, job_id="j2", same_media=_same_url(newer))

    assert indexed.refreshed == old and indexed.removed == ()
    stored = db.get_item(old.id)
    assert stored is not None and stored == indexed.item
    assert (stored.id, stored.created_at, stored.media_id) == (old.id, old.created_at, "g:1")
    assert (stored.title, stored.vcodec, stored.file_size, stored.job_id) == (
        "Fresh",
        "av01",
        99,
        "j2",
    )
    assert db.list_items(LibraryQuery(q="fresh"))[1] == 1


def test_index_file_rewrites_a_row_of_other_media_at_that_path_and_drops_the_rest(
    db: Database, tmp_path: Path
) -> None:
    # The row keeps its id and date (job links to it still work); all it says about the
    # file comes from the new download.
    old = db.insert_item(new_item(tmp_path, "a.pdf", media_id="https://a/x.pdf", size=10))
    extra = db.insert_item(new_item(tmp_path, "a.pdf", media_id="https://a/x.pdf", size=10))
    other = new_item(
        tmp_path,
        "a.pdf",
        media_id="https://b/x.pdf",
        source_url="https://b/x.pdf",
        title="B",
        platform="generic",
        size=50,
    )

    indexed = db.index_file(other, job_id="jb", same_media=_same_url(other))

    assert indexed.refreshed == old
    assert [r.id for r in indexed.removed] == [extra.id]
    items, total = db.list_items(LibraryQuery())
    assert total == 1 and items[0] == indexed.item
    item = indexed.item
    assert (item.id, item.created_at) == (old.id, old.created_at)
    assert (item.media_id, item.source_url, item.title, item.platform) == (
        "https://b/x.pdf",
        "https://b/x.pdf",
        "B",
        "generic",
    )
    assert (item.file_size, item.job_id) == (50, "jb")
    assert db.list_items(LibraryQuery(platform="archive"))[1] == 0


def test_index_file_prefers_a_row_of_the_same_media_over_an_older_one(
    db: Database, tmp_path: Path
) -> None:
    other = db.insert_item(new_item(tmp_path, "a.mp4", media_id="o1", source_url="https://o/1"))
    same = db.insert_item(new_item(tmp_path, "a.mp4", media_id="g:1"))
    newer = new_item(tmp_path, "a.mp4", media_id="g:2")

    indexed = db.index_file(newer, job_id="j2", same_media=_same_url(newer))

    assert indexed.refreshed == same and indexed.removed == (other,)
    assert (indexed.item.id, indexed.item.media_id) == (same.id, "g:1")
    assert db.list_items(LibraryQuery())[1] == 1


def test_index_file_keeps_one_row_of_the_same_media_and_drops_the_rest(
    db: Database, tmp_path: Path
) -> None:
    old = db.insert_item(new_item(tmp_path, "a.mp4", media_id="m1"))
    extra = db.insert_item(new_item(tmp_path, "a.mp4", media_id="m1"))
    newer = new_item(tmp_path, "a.mp4", media_id="m1")

    indexed = db.index_file(newer, job_id="j2", same_media=_same_url(newer))

    assert indexed.item.id == old.id
    assert [r.id for r in indexed.removed] == [extra.id]
    assert db.list_items(LibraryQuery())[1] == 1


def test_index_file_never_touches_rows_of_another_file(db: Database, tmp_path: Path) -> None:
    other = db.insert_item(new_item(tmp_path, "b.mp4", media_id="m1"))
    new = new_item(tmp_path, "a.mp4", media_id="m1")

    db.index_file(new, job_id="j", same_media=_same_url(new))

    assert db.get_item(other.id) == other
    assert db.list_items(LibraryQuery())[1] == 2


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
