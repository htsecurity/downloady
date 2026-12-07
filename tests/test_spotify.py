from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
import respx

from downloady.engines.base import EngineError
from downloady.models import ErrorCode, TrackMeta
from downloady.music import spotify
from downloady.music.http import MusicCollection

FIXTURES = Path(__file__).parent / "fixtures"
EMBED = "https://open.spotify.com/embed"


def _fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def _page(entity: dict[str, object]) -> str:
    data = {"props": {"pageProps": {"state": {"data": {"entity": entity}}}}}
    return f'<script id="__NEXT_DATA__" type="application/json">{json.dumps(data)}</script>'


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        (
            "https://open.spotify.com/track/AAAAAAAAAAAAAAAAAAAAA1",
            ("track", "AAAAAAAAAAAAAAAAAAAAA1"),
        ),
        (
            "https://open.spotify.com/intl-es/track/AAAAAAAAAAAAAAAAAAAAA1?si=abc123&nd=1",
            ("track", "AAAAAAAAAAAAAAAAAAAAA1"),
        ),
        (
            "https://open.spotify.com/embed/album/DDDDDDDDDDDDDDDDDDDDD1",
            ("album", "DDDDDDDDDDDDDDDDDDDDD1"),
        ),
        (
            "https://open.spotify.com/user/someone/playlist/FFFFFFFFFFFFFFFFFFFFF1",
            ("playlist", "FFFFFFFFFFFFFFFFFFFFF1"),
        ),
        (
            "https://play.spotify.com/artist/BBBBBBBBBBBBBBBBBBBBB1",
            ("artist", "BBBBBBBBBBBBBBBBBBBBB1"),
        ),
        ("spotify:album:DDDDDDDDDDDDDDDDDDDDD1", ("album", "DDDDDDDDDDDDDDDDDDDDD1")),
        (
            "spotify:user:someone:playlist:FFFFFFFFFFFFFFFFFFFFF1",
            ("playlist", "FFFFFFFFFFFFFFFFFFFFF1"),
        ),
        ("https://open.spotify.com/episode/AAAAAAAAAAAAAAAAAAAAA1", None),
        ("https://open.spotify.com/track/short", None),
        ("not a url", None),
    ],
)
def test_parse_url_handles_locales_uris_and_queries(
    url: str, expected: tuple[str, str] | None
) -> None:
    assert spotify.parse_url(url) == expected


def test_best_cover_rewrites_listed_sizes_to_original_and_fallback_returns_640() -> None:
    small = "https://i.scdn.co/image/ab67616d00001e02abc123"

    best = spotify.best_cover(small)

    assert best == "https://i.scdn.co/image/ab67616d000082c1abc123"
    assert spotify.cover_fallback(best) == "https://i.scdn.co/image/ab67616d0000b273abc123"
    assert spotify.cover_fallback("https://mosaic.scdn.co/640/x") is None
    assert spotify.best_cover(None) is None


@respx.mock
def test_resolve_track_reads_artists_date_duration_and_cover() -> None:
    respx.get(f"{EMBED}/track/AAAAAAAAAAAAAAAAAAAAA1").respond(
        200, text=_fixture("music_spotify_track.html")
    )

    track = spotify.resolve("https://open.spotify.com/intl-de/track/AAAAAAAAAAAAAAAAAAAAA1?si=x")

    assert isinstance(track, TrackMeta)
    assert track.title == "Paper Lanterns"
    assert track.artists == ["Nova Fieldhouse", "The Quiet Orchard"]
    assert track.album is None  # the track embed has no album: it comes from the match
    assert track.release_date == "2019-04-12"
    assert track.duration == pytest.approx(201.5)
    assert track.explicit is True
    assert track.cover_url == (
        "https://image-cdn-fa.spotifycdn.com/image/ab67616d000082c1aaaa0000aaaa0000aaaa0000aaaa0000aaaa0001"
    )
    assert track.source == "spotify"
    assert track.source_url == "https://open.spotify.com/track/AAAAAAAAAAAAAAAAAAAAA1"


@respx.mock
def test_resolve_album_numbers_tracks_skips_episodes_and_splits_artists_on_nbsp() -> None:
    respx.get(f"{EMBED}/album/DDDDDDDDDDDDDDDDDDDDD1").respond(
        200, text=_fixture("music_spotify_album.html")
    )

    album = spotify.resolve("spotify:album:DDDDDDDDDDDDDDDDDDDDD1")

    assert isinstance(album, MusicCollection)
    assert album.collection_type == "album"
    assert album.title == "Harbour Lights"
    assert album.owner == "Nova Fieldhouse, Lumen, Ash & Co"
    assert [t.title for t in album.tracks] == ["Low Tide", "Signal Fires", "Last Ferry"]
    assert [t.track_number for t in album.tracks] == [1, 2, 4]
    second = album.tracks[1]
    assert second.artists == ["Nova Fieldhouse", "Lumen, Ash & Co"]  # comma inside a name kept
    assert second.album == "Harbour Lights"
    assert second.album_artists == ["Nova Fieldhouse", "Lumen, Ash & Co"]
    assert second.track_total == 4
    assert second.release_date == "2021-09-03"
    assert second.explicit is True
    assert second.cover_url == album.cover_url
    assert album.truncated is False


@respx.mock
def test_resolve_playlist_under_limit_is_not_truncated_and_uses_cover_art() -> None:
    respx.get(f"{EMBED}/playlist/FFFFFFFFFFFFFFFFFFFFF1").respond(
        200, text=_fixture("music_spotify_playlist.html")
    )

    playlist = spotify.resolve("https://open.spotify.com/playlist/FFFFFFFFFFFFFFFFFFFFF1")

    assert isinstance(playlist, MusicCollection)
    assert playlist.collection_type == "playlist"
    assert playlist.owner == "synthetic_user"
    assert playlist.cover_url == "https://mosaic.scdn.co/640/synthetic"
    assert len(playlist.tracks) == 2
    assert playlist.tracks[0].album is None
    assert (playlist.truncated, playlist.warnings) == (False, ())


def test_playlist_with_exactly_100_items_is_flagged_truncated() -> None:
    items = [
        {
            "uri": f"spotify:track:{i:022d}",
            "title": f"Song {i}",
            "subtitle": "Some Artist",
            "duration": 120000,
        }
        for i in range(100)
    ]
    entity = {"type": "playlist", "title": "Big List", "subtitle": "owner", "trackList": items}

    playlist = spotify.parse_embed(_page(entity), "playlist", "F" * 22)

    assert isinstance(playlist, MusicCollection)
    assert len(playlist.tracks) == 100
    assert playlist.truncated is True
    assert playlist.warnings == ("truncated_100",)


def test_artist_page_is_a_top_tracks_collection() -> None:
    entity = {
        "type": "artist",
        "name": "Nova Fieldhouse",
        "title": "Nova Fieldhouse",
        "subtitle": "Top tracks",
        "trackList": [{"uri": f"spotify:track:{'1' * 22}", "title": "Hit", "subtitle": "Nova"}],
    }

    artist = spotify.parse_embed(_page(entity), "artist", "B" * 22)

    assert isinstance(artist, MusicCollection)
    assert artist.collection_type == "artist"
    assert artist.title == "Nova Fieldhouse"
    assert artist.owner == "Nova Fieldhouse"
    assert artist.truncated is False


@respx.mock
def test_not_found_page_maps_to_unavailable() -> None:
    respx.get(f"{EMBED}/track/{'Z' * 22}").respond(200, text=_fixture("music_spotify_404.html"))

    with pytest.raises(EngineError) as info:
        spotify.resolve(f"https://open.spotify.com/track/{'Z' * 22}")

    assert info.value.code == ErrorCode.UNAVAILABLE


@pytest.mark.parametrize(
    ("status", "code"),
    [
        (404, ErrorCode.UNAVAILABLE),
        (429, ErrorCode.RATE_LIMITED),
        (503, ErrorCode.NETWORK),
        (403, ErrorCode.UNKNOWN),
    ],
)
@respx.mock
def test_http_errors_map_to_engine_error_codes(status: int, code: ErrorCode) -> None:
    respx.get(f"{EMBED}/track/{'Y' * 22}").respond(status)

    with pytest.raises(EngineError) as info:
        spotify.resolve(f"https://open.spotify.com/track/{'Y' * 22}")

    assert info.value.code == code


@respx.mock
def test_transport_error_maps_to_network() -> None:
    respx.get(f"{EMBED}/track/{'X' * 22}").mock(side_effect=httpx.ConnectError("boom"))

    with pytest.raises(EngineError) as info:
        spotify.resolve(f"https://open.spotify.com/track/{'X' * 22}")

    assert info.value.code == ErrorCode.NETWORK


@pytest.mark.parametrize(
    "html",
    [
        "<html>no data</html>",
        '<script id="__NEXT_DATA__" type="application/json">{not json</script>',
        '<script id="__NEXT_DATA__" type="application/json">{"props": {}}</script>',
    ],
)
def test_unparseable_pages_map_to_unknown(html: str) -> None:
    with pytest.raises(EngineError) as info:
        spotify.parse_embed(html, "track", "A" * 22)

    assert info.value.code == ErrorCode.UNKNOWN


@respx.mock
def test_short_link_is_followed_to_the_canonical_url() -> None:
    respx.get("https://spotify.link/abc").respond(
        302, headers={"Location": f"https://open.spotify.com/track/{'A' * 21}1?si=1"}
    )
    respx.get(f"https://open.spotify.com/track/{'A' * 21}1").respond(200, text="<html></html>")
    respx.get(f"{EMBED}/track/{'A' * 21}1").respond(200, text=_fixture("music_spotify_track.html"))

    track = spotify.resolve("https://spotify.link/abc")

    assert isinstance(track, TrackMeta)
    assert track.title == "Paper Lanterns"


@respx.mock
def test_short_link_interstitial_body_is_searched_for_a_spotify_url() -> None:
    body = '<a href="https://open.spotify.com/album/DDDDDDDDDDDDDDDDDDDDD1?x=1">open</a>'
    respx.get("https://spotify.link/xyz").respond(200, text=body)
    respx.get(f"{EMBED}/album/DDDDDDDDDDDDDDDDDDDDD1").respond(
        200, text=_fixture("music_spotify_album.html")
    )

    album = spotify.resolve("https://spotify.link/xyz")

    assert isinstance(album, MusicCollection)


@pytest.mark.parametrize(
    ("url", "code"),
    [
        ("https://open.spotify.com/episode/AAAAAAAAAAAAAAAAAAAAA1", ErrorCode.UNSUPPORTED_URL),
        ("https://open.spotify.com/", ErrorCode.INVALID_URL),
    ],
)
def test_unsupported_spotify_urls_raise(url: str, code: ErrorCode) -> None:
    with pytest.raises(EngineError) as info:
        spotify.resolve(url)

    assert info.value.code == code


@pytest.mark.network
def test_network_resolves_a_real_creative_commons_track_and_album() -> None:
    # Kevin MacLeod (incompetech.com, CC BY) - "Sneaky Snitch"
    track = spotify.resolve("https://open.spotify.com/track/4Y8zeYUPDn22jIsYJId8KI")
    album = spotify.resolve("https://open.spotify.com/album/39eDFfHXLBlvrtdLfyrY0r")

    assert isinstance(track, TrackMeta)
    assert track.artists == ["Kevin MacLeod"]
    assert track.duration is not None
    assert isinstance(album, MusicCollection)
    assert album.tracks
    assert album.tracks[0].album == album.title
