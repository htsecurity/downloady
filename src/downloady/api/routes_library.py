"""``/api/library``: list, facets, files, thumbnails, reveal, delete."""

from __future__ import annotations

import asyncio
import logging
import subprocess
import sys
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Response, status
from fastapi.responses import FileResponse
from send2trash import send2trash

from downloady.api.deps import State, TokenRequired
from downloady.db import LibraryQuery, LibrarySort
from downloady.jobs import remove_unused_thumbnail
from downloady.models import LibraryFacets, LibraryItem, LibraryList, MediaKind
from downloady.organizer import prune_empty_dirs
from downloady.system import can_reveal

log = logging.getLogger(__name__)

router = APIRouter(prefix="/api/library", dependencies=TokenRequired)

# Explicit map: ``mimetypes`` is unreliable for these. Anything not listed is sent as a
# download (never rendered), so a downloaded .html/.svg/.js can never run on our origin.
MEDIA_TYPES: dict[str, str] = {
    ".mp4": "video/mp4",
    ".m4v": "video/mp4",
    ".mkv": "video/x-matroska",
    ".webm": "video/webm",
    ".mov": "video/quicktime",
    ".avi": "video/x-msvideo",
    ".ts": "video/mp2t",
    ".m4a": "audio/mp4",
    ".mp3": "audio/mpeg",
    ".opus": "audio/ogg",
    ".ogg": "audio/ogg",
    ".oga": "audio/ogg",
    ".flac": "audio/flac",
    ".wav": "audio/wav",
    ".aac": "audio/aac",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".avif": "image/avif",
}
FILE_CSP = "default-src 'none'; sandbox"
_FILE_HEADERS = {"Content-Security-Policy": FILE_CSP, "Cache-Control": "private, no-cache"}


def media_type_for(path: Path) -> str | None:
    return MEDIA_TYPES.get(path.suffix.lower())


def _item_or_404(state: State, item_id: str) -> LibraryItem:
    item = state.db.get_item(item_id)
    if item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="item_not_found")
    return item


def _existing_file(raw: str | None) -> Path:
    path = Path(raw) if raw else None
    if path is None or not path.is_file():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="file_missing")
    return path


def reveal_command(path: Path) -> list[str]:
    """argv that shows ``path`` in the OS file manager (never through a shell)."""
    if sys.platform == "darwin":
        return ["open", "-R", str(path)]
    if sys.platform == "win32":
        return ["explorer", f"/select,{path}"]
    return ["xdg-open", str(path.parent)]


def open_file_manager(path: Path) -> None:
    subprocess.Popen(  # noqa: S603 (fixed argv, no shell)
        reveal_command(path),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=sys.platform != "win32",
    )


@router.get("")
async def list_library(
    state: State,
    q: Annotated[str | None, Query(max_length=200)] = None,
    kind: MediaKind | None = None,
    platform: str | None = None,
    artist: str | None = None,
    album: str | None = None,
    sort: LibrarySort = "newest",
    limit: Annotated[int, Query(ge=1, le=500)] = 60,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> LibraryList:
    query = LibraryQuery(
        q=q,
        kind=kind,
        platform=platform,
        artist=artist,
        album=album,
        sort=sort,
        limit=limit,
        offset=offset,
    )
    items, total = await asyncio.to_thread(state.db.list_items, query)
    return LibraryList(items=items, total=total)


@router.get("/facets")
async def facets(state: State) -> LibraryFacets:
    return state.db.facets()


@router.get("/{item_id}")
async def get_item(item_id: str, state: State) -> LibraryItem:
    return _item_or_404(state, item_id)


@router.get("/{item_id}/file")
async def get_file(item_id: str, state: State, download: bool = False) -> FileResponse:
    item = _item_or_404(state, item_id)
    path = _existing_file(item.file_path)
    media_type = media_type_for(path)
    if media_type is None or download:
        return FileResponse(
            path,
            media_type=media_type or "application/octet-stream",
            filename=path.name,
            content_disposition_type="attachment",
            headers=_FILE_HEADERS,
        )
    return FileResponse(path, media_type=media_type, headers=_FILE_HEADERS)


@router.get("/{item_id}/thumbnail")
async def get_thumbnail(item_id: str, state: State) -> FileResponse:
    item = _item_or_404(state, item_id)
    path = _existing_file(item.thumbnail_path)
    media_type = media_type_for(path)
    if media_type is None or not media_type.startswith("image/"):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="file_missing")
    headers = {**_FILE_HEADERS, "Cache-Control": "private, max-age=86400"}
    return FileResponse(path, media_type=media_type, headers=headers)


@router.post("/{item_id}/reveal", status_code=status.HTTP_204_NO_CONTENT)
async def reveal(item_id: str, state: State) -> Response:
    item = _item_or_404(state, item_id)
    if not can_reveal():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="reveal_unavailable")
    path = _existing_file(item.file_path)
    try:
        open_file_manager(path)
    except OSError as exc:
        log.warning("Could not open the file manager: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="reveal_unavailable"
        ) from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_item(item_id: str, state: State, delete_file: bool = False) -> Response:
    item = _item_or_404(state, item_id)
    path = Path(item.file_path)
    # Another row still shows this file (e.g. the same gallery added twice): drop only
    # this row, never trash a file the library still uses. Path lookups run in a thread.
    if delete_file and path.exists() and not await asyncio.to_thread(state.db.file_shared, item):
        try:
            await asyncio.to_thread(send2trash, str(path))
        except OSError as exc:
            log.warning("Could not move %s to the trash: %s", path, exc)
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail="trash_failed"
            ) from exc
        root = Path(state.settings.get().download_dir).expanduser()
        await asyncio.to_thread(prune_empty_dirs, path.parent, root)
    await asyncio.to_thread(remove_unused_thumbnail, state.db, item, state.paths.thumbs_dir)
    if state.db.delete_item(item_id):
        state.events.publish("library", {"action": "removed", "item": item})
    return Response(status_code=status.HTTP_204_NO_CONTENT)
