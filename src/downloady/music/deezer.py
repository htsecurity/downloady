"""Deezer metadata from the public API (``https://api.deezer.com``, no key).

Deezer answers errors with HTTP 200 and ``{"error": {"code": ..., "message": ...}}``.
Playlists are paginated and capped at ``MAX_TRACKS`` (then flagged truncated).
"""

from __future__ import annotations

import re
from typing import Any, Literal

import httpx

from downloady.engines.base import EngineError
from downloady.models import ErrorCode, TrackMeta
from downloady.music.http import (
    ClientFactory,
    MusicCollection,
    Resolved,
    as_int,
    as_str,
    final_url,
    get_json,
    make_client,
    unique_names,
)
from downloady.sources import detect_platform

DeezerKind = Literal["track", "album", "playlist", "artist"]

API = "https://api.deezer.com"
PAGE_SIZE = 100
MAX_TRACKS = 2000
ARTIST_TOP_LIMIT = 50

_PATH_RE = re.compile(r"/(track|album|playlist|artist)/(\d+)(?:[/?#]|$)")
_BODY_RE = re.compile(
    r"deezer\.com/(?:[a-z]{2}(?:-[a-z]{2})?/)?(track|album|playlist|artist)/(\d+)"
)
_SHORT_HOSTS = ("link.deezer.com", "deezer.page.link", "dzr.page.link")
# https://developers.deezer.com/api/errors
_ERROR_CODES: dict[int, ErrorCode] = {
    4: ErrorCode.RATE_LIMITED,  # Quota limit exceeded
    700: ErrorCode.NETWORK,  # Service busy
    800: ErrorCode.UNAVAILABLE,  # Data not found
}


def _kind(value: str) -> DeezerKind:
    if value == "track":
        return "track"
    if value == "album":
        return "album"
    if value == "playlist":
        return "playlist"
    return "artist"


def parse_url(url: str) -> tuple[DeezerKind, str] | None:
    """``(kind, id)`` for deezer.com URLs with or without a language prefix."""
    try:
        parsed = httpx.URL(url.strip())
    except (httpx.InvalidURL, TypeError):
        return None
    if parsed.host in _SHORT_HOSTS:
        return None
    match = _PATH_RE.search(parsed.path)
    return (_kind(match.group(1)), match.group(2)) if match else None


def canonical_url(kind: DeezerKind, item_id: str) -> str:
    return f"https://www.deezer.com/{kind}/{item_id}"


def locate(client: httpx.Client, url: str) -> tuple[DeezerKind, str]:
    parsed = parse_url(url)
    if parsed:
        return parsed
    try:
        host = httpx.URL(url.strip()).host
    except (httpx.InvalidURL, TypeError) as exc:
        raise EngineError(ErrorCode.INVALID_URL, f"Not a Deezer URL: {url}") from exc
    if host in _SHORT_HOSTS:
        final, body = final_url(client, url)
        if detect_platform(final)[0] == "deezer":
            resolved = parse_url(final)
            if resolved:
                return resolved
        match = _BODY_RE.search(body)
        if match:
            return _kind(match.group(1)), match.group(2)
    raise EngineError(ErrorCode.UNSUPPORTED_URL, f"Not a Deezer track/album/playlist: {url}")


def api_get(
    client: httpx.Client, path: str, params: dict[str, str | int] | None = None
) -> dict[str, Any]:
    data = get_json(client, f"{API}{path}", params)
    if not isinstance(data, dict):
        raise EngineError(ErrorCode.UNKNOWN, f"Unexpected Deezer response for {path}")
    error = data.get("error")
    if isinstance(error, dict):
        code = as_int(error.get("code")) or 0
        message = as_str(error.get("message")) or "error"
        raise EngineError(_ERROR_CODES.get(code, ErrorCode.UNKNOWN), f"Deezer: {message}")
    return data


def _paginate(client: httpx.Client, path: str, limit: int) -> tuple[list[dict[str, Any]], bool]:
    """All items of a paginated list up to ``limit``; returns ``(items, truncated)``."""
    items: list[dict[str, Any]] = []
    index = 0
    while True:
        page = api_get(client, path, {"index": index, "limit": PAGE_SIZE})
        data = page.get("data")
        batch = [item for item in data if isinstance(item, dict)] if isinstance(data, list) else []
        items.extend(batch)
        index += len(batch)
        total = as_int(page.get("total"))
        has_more = bool(batch) and bool(page.get("next")) and (total is None or index < total)
        if not has_more:
            return items[:limit], len(items) > limit
        if len(items) >= limit:
            return items[:limit], True


def _cover(album: object) -> str | None:
    if not isinstance(album, dict):
        return None
    return as_str(album.get("cover_xl")) or as_str(album.get("cover_big"))


def _artists(item: dict[str, Any]) -> list[str]:
    names: list[str] = []
    contributors = item.get("contributors")
    if isinstance(contributors, list):
        names.extend(str(c["name"]) for c in contributors if isinstance(c, dict) and c.get("name"))
    artist = item.get("artist")
    if not names and isinstance(artist, dict) and as_str(artist.get("name")):
        names.append(str(artist["name"]))
    return unique_names(names)


def _release(value: object) -> str | None:
    text = as_str(value)
    if not text or text.startswith("0000"):
        return None
    return text[:10] if re.match(r"^\d{4}-\d{2}-\d{2}", text) else None


def track_from_item(item: dict[str, Any], **extra: Any) -> TrackMeta | None:
    """A ``TrackMeta`` from any Deezer track object (album/playlist lists included)."""
    track_id = as_int(item.get("id"))
    title = as_str(item.get("title"))
    artists = _artists(item)
    if track_id is None or not title or not artists:
        return None
    album = item.get("album") if isinstance(item.get("album"), dict) else {}
    duration = as_int(item.get("duration"))
    values: dict[str, Any] = {
        "title": title,
        "artists": artists,
        "album": as_str(album.get("title")) if isinstance(album, dict) else None,
        "track_number": as_int(item.get("track_position")),
        "disc_number": as_int(item.get("disk_number")),
        "release_date": _release(item.get("release_date")),
        "duration": float(duration) if duration else None,
        "isrc": as_str(item.get("isrc")),
        "explicit": bool(item.get("explicit_lyrics")),
        "cover_url": _cover(album),
        "source": "deezer",
        "source_id": str(track_id),
        "source_url": canonical_url("track", str(track_id)),
    }
    values.update({key: value for key, value in extra.items() if value is not None})
    return TrackMeta(**values)


def _single_track(client: httpx.Client, track_id: str) -> TrackMeta:
    item = api_get(client, f"/track/{track_id}")
    extra: dict[str, Any] = {}
    album = item.get("album")
    album_id = as_int(album.get("id")) if isinstance(album, dict) else None
    if album_id is not None:
        try:
            album_data = api_get(client, f"/album/{album_id}")
        except EngineError:
            album_data = {}  # album details are a bonus: the track alone is enough
        album_artist = album_data.get("artist")
        if isinstance(album_artist, dict) and as_str(album_artist.get("name")):
            extra["album_artists"] = [str(album_artist["name"])]
        extra["track_total"] = as_int(album_data.get("nb_tracks"))
    track = track_from_item(item, **extra)
    if track is None:
        raise EngineError(ErrorCode.UNKNOWN, "Deezer track has no title or artist")
    return track


def _album(client: httpx.Client, album_id: str) -> MusicCollection:
    data = api_get(client, f"/album/{album_id}")
    title = as_str(data.get("title")) or "Album"
    artist = data.get("artist")
    album_artist = as_str(artist.get("name")) if isinstance(artist, dict) else None
    items, truncated = _paginate(client, f"/album/{album_id}/tracks", MAX_TRACKS)
    cover = _cover(data)
    extra: dict[str, Any] = {
        "album": title,
        "album_artists": [album_artist] if album_artist else None,
        "track_total": as_int(data.get("nb_tracks")) or len(items),
        "release_date": _release(data.get("release_date")),
        "cover_url": cover,
    }
    tracks = [t for t in (track_from_item(item, **extra) for item in items) if t]
    return MusicCollection(
        source="deezer",
        source_id=album_id,
        source_url=canonical_url("album", album_id),
        collection_type="album",
        title=title,
        tracks=tuple(tracks),
        owner=album_artist,
        cover_url=cover,
        truncated=truncated,
        warnings=(f"truncated_{MAX_TRACKS}",) if truncated else (),
    )


def _playlist(client: httpx.Client, playlist_id: str) -> MusicCollection:
    data = api_get(client, f"/playlist/{playlist_id}")
    creator = data.get("creator")
    items, truncated = _paginate(client, f"/playlist/{playlist_id}/tracks", MAX_TRACKS)
    tracks = [t for t in (track_from_item(item) for item in items) if t]
    return MusicCollection(
        source="deezer",
        source_id=playlist_id,
        source_url=canonical_url("playlist", playlist_id),
        collection_type="playlist",
        title=as_str(data.get("title")) or "Playlist",
        tracks=tuple(tracks),
        owner=as_str(creator.get("name")) if isinstance(creator, dict) else None,
        cover_url=as_str(data.get("picture_xl")) or as_str(data.get("picture_big")),
        truncated=truncated,
        warnings=(f"truncated_{MAX_TRACKS}",) if truncated else (),
    )


def _artist(client: httpx.Client, artist_id: str) -> MusicCollection:
    data = api_get(client, f"/artist/{artist_id}")
    top = api_get(client, f"/artist/{artist_id}/top", {"limit": ARTIST_TOP_LIMIT})
    raw = top.get("data")
    items = [item for item in raw if isinstance(item, dict)] if isinstance(raw, list) else []
    tracks = [t for t in (track_from_item(item) for item in items) if t]
    name = as_str(data.get("name")) or "Artist"
    return MusicCollection(
        source="deezer",
        source_id=artist_id,
        source_url=canonical_url("artist", artist_id),
        collection_type="artist",
        title=name,
        tracks=tuple(tracks),
        owner=name,
        cover_url=as_str(data.get("picture_xl")) or as_str(data.get("picture_big")),
    )


def resolve(url: str, *, client_factory: ClientFactory = make_client) -> Resolved:
    """Resolve a Deezer URL (incl. short links) to a ``TrackMeta`` or a ``MusicCollection``."""
    with client_factory() as client:
        kind, item_id = locate(client, url)
        if kind == "track":
            return _single_track(client, item_id)
        if kind == "album":
            return _album(client, item_id)
        if kind == "playlist":
            return _playlist(client, item_id)
        return _artist(client, item_id)
