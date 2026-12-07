from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import respx

from downloady.engines.base import EngineError
from downloady.models import ErrorCode, TrackMeta
from downloady.music import applemusic
from downloady.music.http import MusicCollection

FIXTURES = Path(__file__).parent / "fixtures"
LOOKUP = "https://itunes.apple.com/lookup"


def _json(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://music.apple.com/us/album/small-hours/400001?i=100002", ("song", "100002", "us")),
        ("https://music.apple.com/es/album/small-hours/400001", ("album", "400001", "es")),
        ("https://music.apple.com/gb/song/glasshouse/100002", ("song", "100002", "gb")),
        ("https://music.apple.com/album/400001", ("album", "400001", "us")),
        ("https://music.apple.com/mx/artist/wren-calloway/300001", ("artist", "300001", "mx")),
        (
            "https://music.apple.com/us/playlist/sunday-sketches/pl.synthetic",
            ("playlist", "pl.synthetic", "us"),
        ),
        ("https://itunes.apple.com/us/album/small-hours/id400001", ("album", "400001", "us")),
        ("https://music.apple.com/us/browse", None),
        ("https://example.com/us/album/x/1", None),
    ],
)
def test_parse_url(url: str, expected: tuple[str, str, str] | None) -> None:
    assert applemusic.parse_url(url) == expected


def test_upscale_artwork_handles_sized_and_template_urls() -> None:
    sized = "https://is1-ssl.mzstatic.com/image/thumb/a/cover.jpg/100x100bb.jpg"
    template = "https://is1-ssl.mzstatic.com/image/thumb/a/cover.jpg/{w}x{h}bb.{f}"

    assert applemusic.upscale_artwork(sized) == (
        "https://is1-ssl.mzstatic.com/image/thumb/a/cover.jpg/1200x1200bb.jpg"
    )
    assert applemusic.upscale_artwork(template) == (
        "https://is1-ssl.mzstatic.com/image/thumb/a/cover.jpg/1200x1200bb.jpg"
    )
    assert applemusic.upscale_artwork(None) is None


@respx.mock
def test_resolve_song_from_album_url_with_song_id() -> None:
    route = respx.get(LOOKUP).respond(200, json=_json("music_apple_song.json"))

    track = applemusic.resolve("https://music.apple.com/es/album/small-hours/400001?i=100002")

    assert isinstance(track, TrackMeta)
    assert track.title == "Glasshouse"
    assert track.artists == ["Wren Calloway"]
    assert track.album == "Small Hours"
    assert track.album_artists == ["Wren Calloway"]
    assert (track.track_number, track.track_total, track.disc_number) == (2, 2, 1)
    assert track.release_date == "2018-02-14"
    assert track.duration == pytest.approx(199.0)
    assert track.explicit is True
    assert track.cover_url is not None and track.cover_url.endswith("/1200x1200bb.jpg")
    assert track.source == "apple_music"
    assert route.calls[0].request.url.params["country"] == "es"


@respx.mock
def test_resolve_album_sorts_by_disc_and_track() -> None:
    respx.get(LOOKUP).respond(200, json=_json("music_apple_album.json"))

    album = applemusic.resolve("https://music.apple.com/us/album/small-hours/400001")

    assert isinstance(album, MusicCollection)
    assert album.collection_type == "album"
    assert album.title == "Small Hours"
    assert album.owner == "Wren Calloway"
    assert [(t.disc_number, t.track_number) for t in album.tracks] == [(1, 1), (1, 2), (2, 1)]
    assert album.cover_url is not None and album.cover_url.endswith("/1200x1200bb.jpg")


@respx.mock
def test_resolve_artist_returns_songs_only() -> None:
    header = {"wrapperType": "artist", "artistId": 300001, "artistName": "Wren Calloway"}
    songs = _json("music_apple_song.json")["results"]
    respx.get(LOOKUP).respond(200, json={"resultCount": 2, "results": [header, *songs]})

    artist = applemusic.resolve("https://music.apple.com/us/artist/wren-calloway/300001")

    assert isinstance(artist, MusicCollection)
    assert artist.collection_type == "artist"
    assert artist.title == "Wren Calloway"
    assert len(artist.tracks) == 1


@respx.mock
def test_empty_lookup_is_unavailable() -> None:
    respx.get(LOOKUP).respond(200, json={"resultCount": 0, "results": []})

    with pytest.raises(EngineError) as info:
        applemusic.resolve("https://music.apple.com/us/song/x/1")

    assert info.value.code == ErrorCode.UNAVAILABLE


@respx.mock
def test_playlist_page_is_parsed_and_truncation_detected() -> None:
    html = (FIXTURES / "music_apple_playlist.html").read_text(encoding="utf-8")
    respx.get("https://music.apple.com/us/playlist/pl.synthetic").respond(200, text=html)

    playlist = applemusic.resolve(
        "https://music.apple.com/us/playlist/sunday-sketches/pl.synthetic"
    )

    assert isinstance(playlist, MusicCollection)
    assert playlist.title == "Sunday Sketches"
    assert playlist.owner == "Synthetic Curator"
    assert [t.title for t in playlist.tracks] == ["Paper Boats", "Slow Weather"]
    first = playlist.tracks[0]
    assert first.artists == ["Wren Calloway", "Theo Lark"]
    assert first.album == "Small Hours"
    assert first.cover_url is not None and first.cover_url.endswith("/1200x1200bb.jpg")
    assert playlist.truncated is True  # footer says 120 songs, the page lists 3 items
    assert playlist.warnings == ("truncated_3",)


@pytest.mark.parametrize(
    "html",
    [
        "<html>login wall</html>",
        '<script type="application/json" id="serialized-server-data">{"data": []}</script>',
        '<script type="application/json" id="serialized-server-data">'
        '{"data": [{"data": {"sections": []}}]}</script>',
    ],
)
def test_unparseable_playlists_are_reported_as_unsupported(html: str) -> None:
    with pytest.raises(EngineError) as info:
        applemusic.parse_playlist_page(html, "pl.x", "us")

    assert info.value.code == ErrorCode.UNSUPPORTED_URL
    assert info.value.message == "Apple Music playlists are not supported yet"


def test_non_apple_url_is_unsupported() -> None:
    with pytest.raises(EngineError) as info:
        applemusic.resolve("https://music.apple.com/us/browse")

    assert info.value.code == ErrorCode.UNSUPPORTED_URL


@pytest.mark.network
def test_network_resolves_a_real_creative_commons_song() -> None:
    # Kevin MacLeod (incompetech.com, CC BY) - "Sneaky Snitch" on the album "Mystery"
    track = applemusic.resolve(
        "https://music.apple.com/us/album/sneaky-snitch/1887657994?i=1887658491"
    )

    assert isinstance(track, TrackMeta)
    assert track.artists == ["Kevin MacLeod"]
    assert track.album
