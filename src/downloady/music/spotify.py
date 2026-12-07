"""Spotify metadata from the public embed page (no API keys, no Web API).

``GET https://open.spotify.com/embed/{track|album|playlist|artist}/{id}`` returns HTML whose
``<script id="__NEXT_DATA__">`` holds ``props.pageProps.state.data.entity``. The embed shows
at most 100 playlist items, so a playlist with exactly 100 items is flagged truncated.
"""

from __future__ import annotations

import json
import re
from typing import Any, Literal

import httpx

from downloady.engines.base import EngineError
from downloady.models import ErrorCode, TrackMeta
from downloady.music.http import (
    ClientFactory,
    MusicCollection,
    Resolved,
    as_str,
    final_url,
    get_text,
    log,
    make_client,
    ms_to_seconds,
    unique_names,
)
from downloady.sources import detect_platform

SpotifyKind = Literal["track", "album", "playlist", "artist"]

EMBED_URL = "https://open.spotify.com/embed/{kind}/{id}"
PLAYLIST_EMBED_LIMIT = 100
ARTIST_SEPARATOR = ", "  # the embed joins artist names with a comma + no-break space

_ID = r"[A-Za-z0-9]{22}"
_PATH_RE = re.compile(rf"/(track|album|playlist|artist)/({_ID})(?:[/?#]|$)")
_URI_RE = re.compile(rf"^spotify:(?:user:[^:]+:)?(track|album|playlist|artist):({_ID})$")
_BODY_RE = re.compile(rf"open\.spotify\.com/(?:[a-z-]+/)*(track|album|playlist|artist)/({_ID})")
_NEXT_DATA_RE = re.compile(
    r'<script id="__NEXT_DATA__" type="application/json"[^>]*>(.*?)</script>', re.DOTALL
)
# i.scdn.co cover sizes: 640 (b273), 300 (1e02), 64 (4851) -> original (82c1, up to 2000px).
_COVER_SIZE_RE = re.compile(r"/image/ab67616d0000(?:b273|1e02|4851)([0-9a-f]+)$")
_UNSUPPORTED_PATH_RE = re.compile(r"/(episode|show|genre|collection|user|search|concert)\b")


def parse_url(url: str) -> tuple[SpotifyKind, str] | None:
    """``(kind, id)`` for open.spotify.com URLs (any ``intl-xx``/``embed`` prefix) and URIs."""
    text = url.strip()
    match = _URI_RE.match(text)
    if match:
        return _kind(match.group(1)), match.group(2)
    try:
        path = httpx.URL(text).path
    except (httpx.InvalidURL, TypeError):
        return None
    match = _PATH_RE.search(path)
    if match:
        return _kind(match.group(1)), match.group(2)
    return None


def _kind(value: str) -> SpotifyKind:
    if value == "track":
        return "track"
    if value == "album":
        return "album"
    if value == "playlist":
        return "playlist"
    return "artist"


def canonical_url(kind: SpotifyKind, spotify_id: str) -> str:
    return f"https://open.spotify.com/{kind}/{spotify_id}"


def best_cover(url: str | None) -> str | None:
    """Rewrite an i.scdn.co album cover URL to its original-resolution variant."""
    if not url:
        return None
    return _COVER_SIZE_RE.sub(r"/image/ab67616d000082c1\1", url)


def cover_fallback(url: str | None) -> str | None:
    """The listed 640px variant of an original-resolution cover URL (if it is one)."""
    if not url or "/image/ab67616d000082c1" not in url:
        return None
    return url.replace("/image/ab67616d000082c1", "/image/ab67616d0000b273")


def _resolve_short_link(client: httpx.Client, url: str) -> tuple[SpotifyKind, str]:
    final, body = final_url(client, url)
    if detect_platform(final)[0] == "spotify":
        parsed = parse_url(final)
        if parsed:
            return parsed
    match = _BODY_RE.search(body)
    if match:
        return _kind(match.group(1)), match.group(2)
    raise EngineError(ErrorCode.UNSUPPORTED_URL, f"Not a Spotify track/album/playlist: {url}")


def locate(client: httpx.Client, url: str) -> tuple[SpotifyKind, str]:
    parsed = parse_url(url)
    if parsed:
        return parsed
    host = httpx.URL(url.strip()).host if url.strip().startswith("http") else ""
    if host == "spotify.link" or host.endswith(".spotify.link") or host == "spotify.app.link":
        return _resolve_short_link(client, url)
    if _UNSUPPORTED_PATH_RE.search(url):
        raise EngineError(
            ErrorCode.UNSUPPORTED_URL, "Only Spotify tracks, albums, playlists and artists"
        )
    raise EngineError(ErrorCode.INVALID_URL, f"Not a Spotify track/album/playlist URL: {url}")


def extract_entity(html: str) -> dict[str, Any]:
    """The ``entity`` object of an embed page (404 pages -> UNAVAILABLE)."""
    match = _NEXT_DATA_RE.search(html)
    if not match:
        raise EngineError(ErrorCode.UNKNOWN, "Spotify embed page has no __NEXT_DATA__")
    try:
        data = json.loads(match.group(1))
        page = data["props"]["pageProps"]
    except (json.JSONDecodeError, KeyError, TypeError) as exc:
        raise EngineError(ErrorCode.UNKNOWN, "Spotify embed data could not be parsed") from exc
    if not isinstance(page, dict):
        raise EngineError(ErrorCode.UNKNOWN, "Spotify embed data could not be parsed")
    if page.get("status") == 404 or "state" not in page:
        raise EngineError(ErrorCode.UNAVAILABLE, "Spotify says this item does not exist")
    try:
        entity = page["state"]["data"]["entity"]
    except (KeyError, TypeError) as exc:
        raise EngineError(ErrorCode.UNKNOWN, "Spotify embed has no entity") from exc
    if not isinstance(entity, dict):
        raise EngineError(ErrorCode.UNAVAILABLE, "Spotify embed has no entity")
    return entity


def _largest_image(entity: dict[str, Any]) -> str | None:
    images: list[Any] = []
    cover_art = entity.get("coverArt")
    if isinstance(cover_art, dict) and isinstance(cover_art.get("sources"), list):
        images.extend(cover_art["sources"])
    identity = entity.get("visualIdentity")
    if isinstance(identity, dict) and isinstance(identity.get("image"), list):
        images.extend(identity["image"])
    best: tuple[int, str] | None = None
    for image in images:
        if not isinstance(image, dict) or not as_str(image.get("url")):
            continue
        size = image.get("maxWidth") or image.get("width") or 0
        width = size if isinstance(size, int) else 0
        if best is None or width > best[0]:
            best = (width, str(image["url"]))
    return best[1] if best else None


def _release_date(entity: dict[str, Any]) -> str | None:
    release = entity.get("releaseDate")
    if isinstance(release, dict):
        iso = as_str(release.get("isoString"))
        if iso and re.match(r"^\d{4}-\d{2}-\d{2}", iso):
            return iso[:10]
    return None


def split_artists(subtitle: object) -> list[str]:
    text = as_str(subtitle)
    return unique_names(text.split(ARTIST_SEPARATOR)) if text else []


def _track_from_entity(entity: dict[str, Any], spotify_id: str) -> TrackMeta:
    artists_raw = entity.get("artists")
    names = [
        str(artist["name"])
        for artist in (artists_raw if isinstance(artists_raw, list) else [])
        if isinstance(artist, dict) and as_str(artist.get("name"))
    ]
    artists = unique_names(names) or split_artists(entity.get("subtitle"))
    title = as_str(entity.get("title")) or as_str(entity.get("name"))
    if not title or not artists:
        raise EngineError(ErrorCode.UNKNOWN, "Spotify track has no title or artist")
    return TrackMeta(
        title=title,
        artists=artists,
        release_date=_release_date(entity),
        duration=ms_to_seconds(entity.get("duration")),
        explicit=bool(entity.get("isExplicit")),
        cover_url=best_cover(_largest_image(entity)),
        source="spotify",
        source_id=spotify_id,
        source_url=canonical_url("track", spotify_id),
    )


def _list_item_to_track(item: object, extra: dict[str, Any]) -> TrackMeta | None:
    if not isinstance(item, dict):
        return None
    uri = as_str(item.get("uri")) or ""
    match = _URI_RE.match(uri)
    if not match or match.group(1) != "track":
        return None  # podcasts episodes, local files...
    title = as_str(item.get("title"))
    artists = split_artists(item.get("subtitle"))
    if not title or not artists:
        log.info("Skipping Spotify item without title/artist: %s", uri)
        return None
    track_id = match.group(2)
    return TrackMeta(
        title=title,
        artists=artists,
        duration=ms_to_seconds(item.get("duration")),
        explicit=bool(item.get("isExplicit")),
        source="spotify",
        source_id=track_id,
        source_url=canonical_url("track", track_id),
        **extra,
    )


def _tracks(entity: dict[str, Any]) -> list[object]:
    items = entity.get("trackList")
    return list(items) if isinstance(items, list) else []


def _album(entity: dict[str, Any], album_id: str) -> MusicCollection:
    title = as_str(entity.get("title")) or as_str(entity.get("name")) or "Album"
    album_artists = split_artists(entity.get("subtitle"))
    cover = best_cover(_largest_image(entity))
    items = _tracks(entity)
    tracks: list[TrackMeta] = []
    for number, item in enumerate(items, start=1):
        track = _list_item_to_track(
            item,
            {
                "album": title,
                "album_artists": album_artists,
                "track_number": number,
                "track_total": len(items),
                "release_date": _release_date(entity),
                "cover_url": cover,
            },
        )
        if track:
            tracks.append(track)
    return MusicCollection(
        source="spotify",
        source_id=album_id,
        source_url=canonical_url("album", album_id),
        collection_type="album",
        title=title,
        tracks=tuple(tracks),
        owner=", ".join(album_artists) or None,
        cover_url=cover,
    )


def _playlist_or_artist(
    entity: dict[str, Any], kind: Literal["playlist", "artist"], item_id: str
) -> MusicCollection:
    items = _tracks(entity)
    tracks = [t for t in (_list_item_to_track(item, {}) for item in items) if t]
    name = as_str(entity.get("title")) or as_str(entity.get("name"))
    truncated = kind == "playlist" and len(items) >= PLAYLIST_EMBED_LIMIT
    return MusicCollection(
        source="spotify",
        source_id=item_id,
        source_url=canonical_url(kind, item_id),
        collection_type=kind,
        title=name or kind.title(),
        tracks=tuple(tracks),
        owner=(as_str(entity.get("subtitle")) if kind == "playlist" else name),
        cover_url=best_cover(_largest_image(entity)),
        truncated=truncated,
        warnings=("truncated_100",) if truncated else (),
    )


def parse_embed(html: str, kind: SpotifyKind, item_id: str) -> Resolved:
    entity = extract_entity(html)
    if kind == "track":
        return _track_from_entity(entity, item_id)
    if kind == "album":
        return _album(entity, item_id)
    return _playlist_or_artist(entity, kind, item_id)


def resolve(url: str, *, client_factory: ClientFactory = make_client) -> Resolved:
    """Resolve a Spotify URL/URI to a ``TrackMeta`` or a ``MusicCollection``."""
    with client_factory() as client:
        kind, item_id = locate(client, url)
        html = get_text(client, EMBED_URL.format(kind=kind, id=item_id))
    return parse_embed(html, kind, item_id)
