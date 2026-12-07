from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import respx

from downloady.engines.base import EngineError
from downloady.models import ErrorCode, TrackMeta
from downloady.music import deezer
from downloady.music.http import MusicCollection

FIXTURES = Path(__file__).parent / "fixtures"
API = "https://api.deezer.com"


def _json(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://www.deezer.com/track/900000001", ("track", "900000001")),
        ("https://www.deezer.com/es/track/900000001?utm_source=x", ("track", "900000001")),
        ("https://deezer.com/en/album/800001", ("album", "800001")),
        ("https://www.deezer.com/fr/playlist/600001/", ("playlist", "600001")),
        ("https://www.deezer.com/artist/700001", ("artist", "700001")),
        ("https://link.deezer.com/s/abc", None),
        ("https://www.deezer.com/en/show/1", None),
    ],
)
def test_parse_url(url: str, expected: tuple[str, str] | None) -> None:
    assert deezer.parse_url(url) == expected


@respx.mock
def test_resolve_track_uses_contributors_and_album_details() -> None:
    respx.get(f"{API}/track/900000001").respond(200, json=_json("music_deezer_track.json"))
    respx.get(f"{API}/album/800001").respond(200, json=_json("music_deezer_album.json"))

    track = deezer.resolve("https://www.deezer.com/en/track/900000001")

    assert isinstance(track, TrackMeta)
    assert track.title == "Copper Skies (Radio Edit)"
    assert track.artists == ["Ivo Marlowe", "Sable Kite"]
    assert track.album == "Weather Patterns"
    assert track.album_artists == ["Ivo Marlowe"]
    assert (track.track_number, track.track_total, track.disc_number) == (3, 3, 1)
    assert track.release_date == "2020-05-01"
    assert track.duration == 187.0
    assert track.isrc == "ZZAA12000001"
    assert track.cover_url is not None and track.cover_url.endswith("1000x1000-000000-80-0-0.jpg")
    assert track.source_url == "https://www.deezer.com/track/900000001"


@respx.mock
def test_resolve_track_survives_a_failing_album_lookup() -> None:
    respx.get(f"{API}/track/900000001").respond(200, json=_json("music_deezer_track.json"))
    respx.get(f"{API}/album/800001").respond(500)

    track = deezer.resolve("https://www.deezer.com/track/900000001")

    assert isinstance(track, TrackMeta)
    assert track.album == "Weather Patterns"
    assert track.album_artists == []


@respx.mock
def test_resolve_album_pages_tracks_with_positions_and_isrc() -> None:
    respx.get(f"{API}/album/800001").respond(200, json=_json("music_deezer_album.json"))
    tracks_route = respx.get(f"{API}/album/800001/tracks").respond(
        200, json=_json("music_deezer_album_tracks.json")
    )

    album = deezer.resolve("https://www.deezer.com/album/800001")

    assert isinstance(album, MusicCollection)
    assert album.collection_type == "album"
    assert album.owner == "Ivo Marlowe"
    assert [t.track_number for t in album.tracks] == [1, 2, 3]
    assert all(t.album == "Weather Patterns" for t in album.tracks)
    assert all(t.album_artists == ["Ivo Marlowe"] for t in album.tracks)
    assert album.tracks[1].explicit is True
    assert album.tracks[0].isrc == "ZZAA12000001"
    assert tracks_route.calls[0].request.url.params["index"] == "0"


@respx.mock
def test_resolve_playlist_follows_pagination() -> None:
    respx.get(f"{API}/playlist/600001").respond(200, json=_json("music_deezer_playlist.json"))
    route = respx.get(f"{API}/playlist/600001/tracks")
    route.side_effect = [
        respx.MockResponse(200, json=_json("music_deezer_playlist_tracks_1.json")),
        respx.MockResponse(200, json=_json("music_deezer_playlist_tracks_2.json")),
    ]

    playlist = deezer.resolve("https://www.deezer.com/fr/playlist/600001")

    assert isinstance(playlist, MusicCollection)
    assert playlist.owner == "synthetic_listener"
    assert [t.title for t in playlist.tracks] == ["Neon Rivers", "Quiet Engines", "Harbor Static"]
    assert playlist.tracks[0].album == "Night Shapes"
    assert playlist.truncated is False
    assert [call.request.url.params["index"] for call in route.calls] == ["0", "2"]


@respx.mock
def test_playlist_over_the_cap_is_truncated(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(deezer, "MAX_TRACKS", 2)
    respx.get(f"{API}/playlist/600001").respond(200, json=_json("music_deezer_playlist.json"))
    respx.get(f"{API}/playlist/600001/tracks").respond(
        200, json=_json("music_deezer_playlist_tracks_1.json")
    )

    playlist = deezer.resolve("https://www.deezer.com/playlist/600001")

    assert isinstance(playlist, MusicCollection)
    assert len(playlist.tracks) == 2
    assert playlist.truncated is True
    assert playlist.warnings == ("truncated_2",)


@respx.mock
def test_resolve_artist_top_tracks() -> None:
    respx.get(f"{API}/artist/700001").respond(
        200, json={"id": 700001, "name": "Ivo Marlowe", "picture_xl": "https://x/1000.jpg"}
    )
    respx.get(f"{API}/artist/700001/top").respond(
        200, json=_json("music_deezer_playlist_tracks_1.json")
    )

    artist = deezer.resolve("https://www.deezer.com/artist/700001")

    assert isinstance(artist, MusicCollection)
    assert artist.collection_type == "artist"
    assert artist.title == "Ivo Marlowe"
    assert len(artist.tracks) == 2


@pytest.mark.parametrize(
    ("error", "code"),
    [
        ({"type": "DataException", "message": "no data", "code": 800}, ErrorCode.UNAVAILABLE),
        (
            {"type": "Exception", "message": "Quota limit exceeded", "code": 4},
            ErrorCode.RATE_LIMITED,
        ),
        ({"type": "Exception", "message": "Service busy", "code": 700}, ErrorCode.NETWORK),
        ({"type": "ParameterException", "message": "bad", "code": 500}, ErrorCode.UNKNOWN),
    ],
)
@respx.mock
def test_api_errors_in_a_200_body_map_to_codes(error: dict[str, Any], code: ErrorCode) -> None:
    respx.get(f"{API}/track/1").respond(200, json={"error": error})

    with pytest.raises(EngineError) as info:
        deezer.resolve("https://www.deezer.com/track/1")

    assert info.value.code == code


@respx.mock
def test_short_link_redirect_is_followed() -> None:
    respx.get("https://link.deezer.com/s/abc").respond(
        302, headers={"Location": "https://www.deezer.com/en/track/900000001?host=1"}
    )
    respx.get("https://www.deezer.com/en/track/900000001").respond(200, text="<html></html>")
    respx.get(f"{API}/track/900000001").respond(200, json=_json("music_deezer_track.json"))
    respx.get(f"{API}/album/800001").respond(200, json=_json("music_deezer_album.json"))

    track = deezer.resolve("https://link.deezer.com/s/abc")

    assert isinstance(track, TrackMeta)
    assert track.source_id == "900000001"


@respx.mock
def test_short_link_body_fallback_and_unsupported() -> None:
    respx.get("https://deezer.page.link/abc").respond(
        200, text='<meta content="https://www.deezer.com/album/800001">'
    )
    respx.get("https://deezer.page.link/none").respond(200, text="<html>nothing</html>")
    respx.get(f"{API}/album/800001").respond(200, json=_json("music_deezer_album.json"))
    respx.get(f"{API}/album/800001/tracks").respond(
        200, json=_json("music_deezer_album_tracks.json")
    )

    album = deezer.resolve("https://deezer.page.link/abc")
    with pytest.raises(EngineError) as info:
        deezer.resolve("https://deezer.page.link/none")

    assert isinstance(album, MusicCollection)
    assert info.value.code == ErrorCode.UNSUPPORTED_URL


def test_track_from_item_skips_items_without_artist() -> None:
    assert deezer.track_from_item({"id": 1, "title": "x"}) is None


@pytest.mark.network
def test_network_resolves_a_real_creative_commons_track() -> None:
    # Kevin MacLeod (incompetech.com, CC BY) - "Sneaky Snitch"
    track = deezer.resolve("https://www.deezer.com/track/2124280777")

    assert isinstance(track, TrackMeta)
    assert track.artists == ["Kevin MacLeod"]
    assert track.isrc
