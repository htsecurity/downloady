from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from downloady.api import routes_library
from downloady.api.deps import AppState
from downloady.models import LibraryItem, MediaKind, NewLibraryItem
from tests.conftest import Api, Dirs


def state(api: Api) -> AppState:
    app_state: AppState = api.app.state.downloady
    return app_state


def add_item(api: Api, path: Path, **fields: Any) -> LibraryItem:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_bytes(bytes(range(256)) * 4)
    base: dict[str, Any] = {
        "kind": MediaKind.VIDEO,
        "file_path": str(path),
        "title": path.stem,
        "platform": "archive",
        "source_url": "https://archive.org/details/synthetic",
    }
    return state(api).db.insert_item(NewLibraryItem.model_validate({**base, **fields}))


@pytest.fixture
def clip(api: Api, downloady_dirs: Dirs) -> LibraryItem:
    return add_item(api, downloady_dirs.downloads / "Videos" / "Synthetic Clip.mp4")


def test_list_search_and_facets(api: Api, downloady_dirs: Dirs) -> None:
    add_item(api, downloady_dirs.downloads / "a.opus", kind=MediaKind.MUSIC, artist="Señor Synth")
    add_item(api, downloady_dirs.downloads / "b.mp4", title="Open Movie")

    found = api.client.get("/api/library?q=señor", headers=api.auth).json()
    music = api.client.get("/api/library?kind=music&sort=title", headers=api.auth).json()
    facets = api.client.get("/api/library/facets", headers=api.auth).json()

    assert [i["artist"] for i in found["items"]] == ["Señor Synth"]
    assert music["total"] == 1
    assert facets["kinds"] == {"music": 1, "video": 1}
    assert facets["total_items"] == 2 and facets["total_size"] == 2048


def test_library_rejects_bad_query(api: Api) -> None:
    assert api.client.get("/api/library?sort=random", headers=api.auth).status_code == 422
    assert api.client.get("/api/library?limit=501", headers=api.auth).status_code == 422
    assert api.client.get("/api/library?kind=nope", headers=api.auth).status_code == 422


def test_get_item_and_404(api: Api, clip: LibraryItem) -> None:
    assert api.client.get(f"/api/library/{clip.id}", headers=api.auth).json()["id"] == clip.id
    assert api.client.get("/api/library/nope", headers=api.auth).status_code == 404


def test_file_streaming_with_range_and_query_token(api: Api, clip: LibraryItem) -> None:
    url = f"/api/library/{clip.id}/file?token={api.token}"

    full = api.client.get(url)
    partial = api.client.get(url, headers={"Range": "bytes=10-19"})

    assert full.status_code == 200
    assert full.headers["content-type"] == "video/mp4"
    assert full.headers["accept-ranges"] == "bytes"
    assert "content-disposition" not in full.headers
    assert len(full.content) == 1024
    assert partial.status_code == 206
    assert partial.headers["content-range"] == "bytes 10-19/1024"
    assert partial.content == bytes(range(10, 20))
    assert partial.headers["content-security-policy"] == routes_library.FILE_CSP


def test_file_download_disposition(api: Api, clip: LibraryItem) -> None:
    response = api.client.get(f"/api/library/{clip.id}/file?download=1", headers=api.auth)

    assert response.headers["content-disposition"].startswith("attachment;")
    assert "Synthetic%20Clip.mp4" in response.headers["content-disposition"]


@pytest.mark.parametrize(
    ("name", "media_type"),
    [
        ("a.opus", "audio/ogg"),
        ("a.m4a", "audio/mp4"),
        ("a.mkv", "video/x-matroska"),
        ("a.webm", "video/webm"),
        ("a.flac", "audio/flac"),
        ("a.mp3", "audio/mpeg"),
    ],
)
def test_media_types(api: Api, downloady_dirs: Dirs, name: str, media_type: str) -> None:
    item = add_item(api, downloady_dirs.downloads / name)

    response = api.client.get(f"/api/library/{item.id}/file", headers=api.auth)

    assert response.headers["content-type"].split(";")[0] == media_type


def test_unknown_type_is_never_rendered_inline(api: Api, downloady_dirs: Dirs) -> None:
    item = add_item(api, downloady_dirs.downloads / "page.html", kind=MediaKind.FILE)

    response = api.client.get(f"/api/library/{item.id}/file", headers=api.auth)

    assert response.headers["content-type"] == "application/octet-stream"
    assert response.headers["content-disposition"].startswith("attachment;")


def test_missing_file_is_404_and_flagged(api: Api, clip: LibraryItem) -> None:
    Path(clip.file_path).unlink()

    response = api.client.get(f"/api/library/{clip.id}/file", headers=api.auth)
    item = api.client.get(f"/api/library/{clip.id}", headers=api.auth).json()

    assert response.status_code == 404
    assert item["missing"] is True


def test_thumbnail(api: Api, downloady_dirs: Dirs) -> None:
    thumb = downloady_dirs.data / "thumbs" / "t.jpg"
    thumb.parent.mkdir(parents=True, exist_ok=True)
    thumb.write_bytes(b"\xff\xd8\xff")
    with_thumb = add_item(api, downloady_dirs.downloads / "x.mp4", thumbnail_path=str(thumb))
    without = add_item(api, downloady_dirs.downloads / "y.mp4")

    ok = api.client.get(f"/api/library/{with_thumb.id}/thumbnail", headers=api.auth)
    missing = api.client.get(f"/api/library/{without.id}/thumbnail", headers=api.auth)

    assert ok.status_code == 200 and ok.headers["content-type"] == "image/jpeg"
    assert missing.status_code == 404


def test_thumbnail_that_is_not_an_image_is_404(api: Api, downloady_dirs: Dirs) -> None:
    fake = downloady_dirs.downloads / "thumb.svg"
    fake.parent.mkdir(parents=True, exist_ok=True)
    fake.write_text("<svg/>")
    item = add_item(api, downloady_dirs.downloads / "z.mp4", thumbnail_path=str(fake))

    assert api.client.get(f"/api/library/{item.id}/thumbnail", headers=api.auth).status_code == 404


def test_reveal_uses_argv_without_shell(
    api: Api, clip: LibraryItem, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[list[str]] = []
    monkeypatch.setattr(routes_library, "can_reveal", lambda: True)  # CI Linux has no desktop
    monkeypatch.setattr(routes_library.subprocess, "Popen", lambda argv, **_kw: calls.append(argv))

    response = api.client.post(f"/api/library/{clip.id}/reveal", headers=api.auth)

    assert response.status_code == 204
    assert calls == [routes_library.reveal_command(Path(clip.file_path))]


def test_reveal_failure_is_409(
    api: Api, clip: LibraryItem, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*_a: object, **_k: object) -> None:
        raise OSError("no file manager")

    monkeypatch.setattr(routes_library.subprocess, "Popen", boom)

    response = api.client.post(f"/api/library/{clip.id}/reveal", headers=api.auth)

    assert response.status_code == 409


def test_reveal_unavailable_when_disabled(
    api: Api, clip: LibraryItem, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DOWNLOADY_NO_REVEAL", "1")

    response = api.client.post(f"/api/library/{clip.id}/reveal", headers=api.auth)

    assert response.status_code == 409
    assert response.json() == {"detail": "reveal_unavailable"}


@pytest.mark.parametrize(
    ("platform", "argv0"),
    [("darwin", "open"), ("win32", "explorer"), ("linux", "xdg-open")],
)
def test_reveal_command_per_os(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, platform: str, argv0: str
) -> None:
    monkeypatch.setattr(routes_library.sys, "platform", platform)

    argv = routes_library.reveal_command(tmp_path / "a b.mp4")

    assert argv[0] == argv0
    if platform == "linux":
        assert argv[1] == str(tmp_path)


def test_delete_keeps_file_by_default(api: Api, clip: LibraryItem, no_trash: list[str]) -> None:
    response = api.client.delete(f"/api/library/{clip.id}", headers=api.auth)

    assert response.status_code == 204
    assert Path(clip.file_path).exists()
    assert no_trash == []
    assert api.client.get(f"/api/library/{clip.id}", headers=api.auth).status_code == 404


def test_delete_file_goes_to_trash(api: Api, clip: LibraryItem, no_trash: list[str]) -> None:
    response = api.client.delete(f"/api/library/{clip.id}?delete_file=true", headers=api.auth)

    assert response.status_code == 204
    assert no_trash == [clip.file_path]


def test_delete_trash_failure_keeps_record(
    api: Api, clip: LibraryItem, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(_path: str) -> None:
        raise OSError("trash unavailable")

    monkeypatch.setattr(routes_library, "send2trash", fail)

    response = api.client.delete(f"/api/library/{clip.id}?delete_file=true", headers=api.auth)

    assert response.status_code == 409
    assert api.client.get(f"/api/library/{clip.id}", headers=api.auth).status_code == 200


def test_library_needs_token(api: Api, clip: LibraryItem) -> None:
    assert api.client.get(f"/api/library/{clip.id}/file").status_code == 401
    assert api.client.delete(f"/api/library/{clip.id}?token={api.token}").status_code == 401


def test_trashing_the_last_file_prunes_empty_folders_inside_downloads(
    api: Api, downloady_dirs: Dirs, no_trash: list[str]
) -> None:
    album = downloady_dirs.downloads / "Music" / "Artist" / "Album"
    lone = add_item(api, album / "01 - Only.opus", kind=MediaKind.MUSIC)
    keep = add_item(api, downloady_dirs.downloads / "Music" / "Other" / "Song.opus")

    response = api.client.delete(f"/api/library/{lone.id}?delete_file=true", headers=api.auth)

    assert response.status_code == 204
    assert no_trash == [lone.file_path]
    assert not (downloady_dirs.downloads / "Music" / "Artist").exists()
    assert (downloady_dirs.downloads / "Music").is_dir()  # still holds "Other"
    assert Path(keep.file_path).exists()
    assert downloady_dirs.downloads.is_dir()


def test_deleting_a_file_another_item_still_uses_only_drops_the_row(
    api: Api, downloady_dirs: Dirs, no_trash: list[str]
) -> None:
    # Arrange: two rows for one file (a gallery added twice before the fix).
    path = downloady_dirs.downloads / "Images" / "web" / "pic.jpg"
    first = add_item(api, path, kind=MediaKind.IMAGE)
    second = add_item(api, path, kind=MediaKind.IMAGE)

    # Act
    response = api.client.delete(f"/api/library/{first.id}?delete_file=true", headers=api.auth)

    # Assert
    assert response.status_code == 204
    assert no_trash == []
    assert path.is_file()
    assert api.client.get(f"/api/library/{first.id}", headers=api.auth).status_code == 404
    assert api.client.get(f"/api/library/{second.id}", headers=api.auth).status_code == 200


def _thumb(api: Api, name: str) -> Path:
    thumbs = state(api).paths.thumbs_dir
    thumbs.mkdir(parents=True, exist_ok=True)
    path = thumbs / name
    path.write_bytes(b"\xff\xd8\xff")
    return path


def test_delete_removes_the_items_thumbnail(api: Api, downloady_dirs: Dirs) -> None:
    thumb = _thumb(api, "job-1.jpg")
    item = add_item(api, downloady_dirs.downloads / "a.mp4", thumbnail_path=str(thumb))

    response = api.client.delete(f"/api/library/{item.id}", headers=api.auth)

    assert response.status_code == 204
    assert not thumb.exists()


def test_delete_keeps_a_thumbnail_another_item_uses(api: Api, downloady_dirs: Dirs) -> None:
    thumb = _thumb(api, "shared.jpg")
    item = add_item(api, downloady_dirs.downloads / "a.mp4", thumbnail_path=str(thumb))
    add_item(api, downloady_dirs.downloads / "b.mp4", thumbnail_path=str(thumb))

    api.client.delete(f"/api/library/{item.id}", headers=api.auth)

    assert thumb.is_file()


def test_delete_never_removes_a_thumbnail_outside_the_thumbs_folder(
    api: Api, downloady_dirs: Dirs
) -> None:
    outside = downloady_dirs.downloads / "cover.jpg"
    outside.parent.mkdir(parents=True, exist_ok=True)
    outside.write_bytes(b"\xff\xd8\xff")
    item = add_item(api, downloady_dirs.downloads / "a.mp4", thumbnail_path=str(outside))

    api.client.delete(f"/api/library/{item.id}", headers=api.auth)

    assert outside.is_file()


def test_delete_runs_its_path_lookups_off_the_event_loop(
    api: Api, clip: LibraryItem, no_trash: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    db = state(api).db
    on_loop: list[bool] = []

    def spy(lookup: Any) -> Any:
        def wrapped(item: LibraryItem) -> bool:
            on_loop.append(_loop_running())
            result: bool = lookup(item)
            return result

        return wrapped

    monkeypatch.setattr(db, "file_shared", spy(db.file_shared))
    monkeypatch.setattr(db, "thumbnail_shared", spy(db.thumbnail_shared))
    thumb = _thumb(api, "lookup.jpg")
    item = add_item(api, Path(clip.file_path).with_name("b.mp4"), thumbnail_path=str(thumb))

    response = api.client.delete(f"/api/library/{item.id}?delete_file=true", headers=api.auth)

    assert response.status_code == 204
    assert on_loop == [False, False]
    assert not thumb.exists()


def _loop_running() -> bool:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return False
    return True
