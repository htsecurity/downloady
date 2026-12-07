"""Apple Music metadata from the public iTunes lookup API (no key).

Songs, albums and artists use ``https://itunes.apple.com/lookup``. Playlists (``pl.*``) are
read best effort from the ``serialized-server-data`` JSON embedded in the public page.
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
    as_int,
    as_str,
    get_json,
    get_text,
    log,
    make_client,
    ms_to_seconds,
    unique_names,
)

AppleKind = Literal["song", "album", "artist", "playlist"]

LOOKUP_URL = "https://itunes.apple.com/lookup"
ARTIST_TOP_LIMIT = 50
COVER_SIZE = "1200x1200bb"
PLAYLIST_UNSUPPORTED = "Apple Music playlists are not supported yet"

_COUNTRY_RE = re.compile(r"^[a-z]{2}$")
_ARTWORK_SIZE_RE = re.compile(r"/\d+x\d+bb(\.[a-z]+)$")
_SERVER_DATA_RE = re.compile(
    r'<script type="application/json" id="serialized-server-data">(.*?)</script>', re.DOTALL
)
_COUNT_RE = re.compile(r"(\d[\d.,  ]*)")


def parse_url(url: str) -> tuple[AppleKind, str, str] | None:
    """``(kind, id, country)`` for music.apple.com / itunes.apple.com URLs."""
    try:
        parsed = httpx.URL(url.strip())
    except (httpx.InvalidURL, TypeError):
        return None
    if parsed.host not in ("music.apple.com", "itunes.apple.com", "geo.music.apple.com"):
        return None
    parts = [part for part in parsed.path.split("/") if part]
    country = "us"
    if parts and _COUNTRY_RE.match(parts[0]):
        country = parts.pop(0)
    if len(parts) < 2:
        return None
    kind, last = parts[0], parts[-1].removeprefix("id")
    song_id = parsed.params.get("i")
    if kind == "album" and song_id and song_id.isdigit():
        return "song", song_id, country
    if kind == "playlist" and last.startswith("pl."):
        return "playlist", last, country
    if kind in ("album", "song", "artist") and last.isdigit():
        return _kind(kind), last, country
    return None


def _kind(value: str) -> AppleKind:
    if value == "album":
        return "album"
    if value == "song":
        return "song"
    return "artist"


def canonical_url(kind: AppleKind, item_id: str, country: str) -> str:
    return f"https://music.apple.com/{country}/{kind}/{item_id}"


def upscale_artwork(url: object) -> str | None:
    text = as_str(url)
    if not text:
        return None
    if "{w}x{h}" in text:
        return text.replace("{w}x{h}bb.{f}", f"{COVER_SIZE}.jpg").replace("{w}x{h}", "1200x1200")
    return _ARTWORK_SIZE_RE.sub(rf"/{COVER_SIZE}\1", text)


def lookup(client: httpx.Client, params: dict[str, str | int]) -> list[dict[str, Any]]:
    data = get_json(client, LOOKUP_URL, params)
    results = data.get("results") if isinstance(data, dict) else None
    if not isinstance(results, list):
        raise EngineError(ErrorCode.UNKNOWN, "Unexpected iTunes lookup response")
    items = [item for item in results if isinstance(item, dict)]
    if not items:
        raise EngineError(ErrorCode.UNAVAILABLE, "Apple Music says this item does not exist")
    return items


def _songs(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [item for item in items if item.get("wrapperType") == "track"]


def _release(value: object) -> str | None:
    text = as_str(value)
    return text[:10] if text and re.match(r"^\d{4}-\d{2}-\d{2}", text) else None


def track_from_song(item: dict[str, Any], country: str) -> TrackMeta | None:
    song_id = as_int(item.get("trackId"))
    title = as_str(item.get("trackName"))
    artist = as_str(item.get("artistName"))
    if song_id is None or not title or not artist:
        return None
    album_artist = as_str(item.get("collectionArtistName")) or artist
    return TrackMeta(
        title=title,
        artists=[artist],
        album=as_str(item.get("collectionName")),
        album_artists=[album_artist],
        track_number=as_int(item.get("trackNumber")),
        track_total=as_int(item.get("trackCount")),
        disc_number=as_int(item.get("discNumber")),
        release_date=_release(item.get("releaseDate")),
        duration=ms_to_seconds(item.get("trackTimeMillis")),
        explicit=item.get("trackExplicitness") == "explicit",
        cover_url=upscale_artwork(item.get("artworkUrl100")),
        source="apple_music",
        source_id=str(song_id),
        source_url=canonical_url("song", str(song_id), country),
    )


def _song(client: httpx.Client, song_id: str, country: str) -> TrackMeta:
    songs = _songs(lookup(client, {"id": song_id, "country": country}))
    track = track_from_song(songs[0], country) if songs else None
    if track is None:
        raise EngineError(ErrorCode.UNAVAILABLE, "Apple Music song not found")
    return track


def _album(client: httpx.Client, album_id: str, country: str) -> MusicCollection:
    items = lookup(client, {"id": album_id, "entity": "song", "country": country, "limit": 200})
    header = next((i for i in items if i.get("wrapperType") == "collection"), {})
    songs = sorted(
        _songs(items),
        key=lambda s: (as_int(s.get("discNumber")) or 1, as_int(s.get("trackNumber")) or 0),
    )
    tracks = [t for t in (track_from_song(song, country) for song in songs) if t]
    owner = as_str(header.get("artistName"))
    if owner:  # the album header names the real album artist (compilations included)
        tracks = [t.model_copy(update={"album_artists": [owner]}) for t in tracks]
    return MusicCollection(
        source="apple_music",
        source_id=album_id,
        source_url=canonical_url("album", album_id, country),
        collection_type="album",
        title=as_str(header.get("collectionName")) or (tracks[0].album if tracks else None) or "",
        tracks=tuple(tracks),
        owner=owner,
        cover_url=upscale_artwork(header.get("artworkUrl100")),
    )


def _artist(client: httpx.Client, artist_id: str, country: str) -> MusicCollection:
    params: dict[str, str | int] = {
        "id": artist_id,
        "entity": "song",
        "country": country,
        "limit": ARTIST_TOP_LIMIT,
    }
    items = lookup(client, params)
    header = next((i for i in items if i.get("wrapperType") == "artist"), {})
    tracks = [t for t in (track_from_song(song, country) for song in _songs(items)) if t]
    name = as_str(header.get("artistName")) or (tracks[0].artists[0] if tracks else "Artist")
    return MusicCollection(
        source="apple_music",
        source_id=artist_id,
        source_url=canonical_url("artist", artist_id, country),
        collection_type="artist",
        title=name,
        tracks=tuple(tracks),
        owner=name,
        cover_url=tracks[0].cover_url if tracks else None,
    )


# --------------------------------------------------------------------------- playlists


def _page_sections(html: str) -> list[dict[str, Any]]:
    match = _SERVER_DATA_RE.search(html)
    if not match:
        raise EngineError(ErrorCode.UNSUPPORTED_URL, PLAYLIST_UNSUPPORTED)
    try:
        data = json.loads(match.group(1))
        sections = data["data"][0]["data"]["sections"]
    except (json.JSONDecodeError, KeyError, IndexError, TypeError) as exc:
        raise EngineError(ErrorCode.UNSUPPORTED_URL, PLAYLIST_UNSUPPORTED) from exc
    if not isinstance(sections, list):
        raise EngineError(ErrorCode.UNSUPPORTED_URL, PLAYLIST_UNSUPPORTED)
    return [section for section in sections if isinstance(section, dict)]


def _section_items(sections: list[dict[str, Any]], kind: str) -> list[dict[str, Any]]:
    for section in sections:
        if section.get("itemKind") == kind and isinstance(section.get("items"), list):
            return [item for item in section["items"] if isinstance(item, dict)]
    return []


def _link_titles(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    return unique_names(
        [str(link["title"]) for link in value if isinstance(link, dict) and link.get("title")]
    )


def _artwork(item: dict[str, Any]) -> str | None:
    artwork = item.get("artwork")
    if isinstance(artwork, dict) and isinstance(artwork.get("dictionary"), dict):
        return upscale_artwork(artwork["dictionary"].get("url"))
    return None


def _playlist_track(item: dict[str, Any], country: str) -> TrackMeta | None:
    descriptor = item.get("contentDescriptor")
    if not isinstance(descriptor, dict) or descriptor.get("kind") != "song":
        return None
    identifiers = descriptor.get("identifiers")
    song_id = as_str(identifiers.get("storeAdamID")) if isinstance(identifiers, dict) else None
    title = as_str(item.get("title"))
    artists = _link_titles(item.get("subtitleLinks"))
    if not song_id or not title or not artists:
        log.info("Skipping Apple Music playlist item without id/title/artist")
        return None
    albums = _link_titles(item.get("tertiaryLinks"))
    return TrackMeta(
        title=title,
        artists=artists,
        album=albums[0] if albums else None,
        duration=ms_to_seconds(item.get("duration")),
        cover_url=_artwork(item),
        source="apple_music",
        source_id=song_id,
        source_url=canonical_url("song", song_id, country),
    )


def _declared_count(sections: list[dict[str, Any]]) -> int | None:
    footer = _section_items(sections, "containerDetailTracklistFooterLockup")
    description = as_str(footer[0].get("description")) if footer else None
    match = _COUNT_RE.search(description or "")
    if not match:
        return None
    digits = re.sub(r"\D", "", match.group(1))
    return int(digits) if digits else None


def parse_playlist_page(html: str, playlist_id: str, country: str) -> MusicCollection:
    sections = _page_sections(html)
    header_items = _section_items(sections, "containerDetailHeaderLockup")
    header = header_items[0] if header_items else {}
    items = _section_items(sections, "trackLockup")
    tracks = [t for t in (_playlist_track(item, country) for item in items) if t]
    if not tracks:
        raise EngineError(ErrorCode.UNSUPPORTED_URL, PLAYLIST_UNSUPPORTED)
    declared = _declared_count(sections)
    truncated = declared is not None and declared > len(items)
    owners = _link_titles(header.get("subtitleLinks"))
    return MusicCollection(
        source="apple_music",
        source_id=playlist_id,
        source_url=canonical_url("playlist", playlist_id, country),
        collection_type="playlist",
        title=as_str(header.get("title")) or "Playlist",
        tracks=tuple(tracks),
        owner=owners[0] if owners else None,
        cover_url=_artwork(header),
        truncated=truncated,
        warnings=(f"truncated_{len(items)}",) if truncated else (),
    )


def resolve(url: str, *, client_factory: ClientFactory = make_client) -> Resolved:
    """Resolve an Apple Music URL to a ``TrackMeta`` or a ``MusicCollection``."""
    parsed = parse_url(url)
    if parsed is None:
        raise EngineError(
            ErrorCode.UNSUPPORTED_URL, f"Not an Apple Music song/album/playlist: {url}"
        )
    kind, item_id, country = parsed
    with client_factory() as client:
        if kind == "song":
            return _song(client, item_id, country)
        if kind == "album":
            return _album(client, item_id, country)
        if kind == "artist":
            return _artist(client, item_id, country)
        html = get_text(client, f"https://music.apple.com/{country}/playlist/{item_id}")
    return parse_playlist_page(html, item_id, country)
