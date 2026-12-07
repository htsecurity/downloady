from __future__ import annotations

import threading
from typing import Any

import pytest

from downloady.engines.base import EngineError
from downloady.models import ErrorCode, TrackMeta
from downloady.music import matcher


def _track(**overrides: Any) -> TrackMeta:
    values: dict[str, Any] = {
        "title": "Harbor Lights",
        "artists": ["Nova Fieldhouse"],
        "album": "Night Ferry",
        "duration": 137.0,
        "source": "spotify",
        "source_id": "A" * 22,
        "source_url": "https://open.spotify.com/track/" + "A" * 22,
    }
    values.update(overrides)
    return TrackMeta(**values)


def _song(
    video_id: str,
    title: str,
    artists: list[str],
    seconds: int | None,
    album: str | None = None,
    **extra: Any,
) -> dict[str, Any]:
    result: dict[str, Any] = {
        "category": "Songs",
        "resultType": "song",
        "title": title,
        "videoId": video_id,
        "videoType": "MUSIC_VIDEO_TYPE_ATV",
        "artists": [{"name": name, "id": f"UC{name}"} for name in artists],
        "album": {"name": album, "id": "MPREb_x"} if album else None,
        "duration_seconds": seconds,
        "isExplicit": False,
        "thumbnails": [
            {"url": f"https://lh3.googleusercontent.com/{video_id}=w60-h60-l90-rj", "width": 60},
            {"url": f"https://lh3.googleusercontent.com/{video_id}=w120-h120-l90-rj", "width": 120},
        ],
    }
    result.update(extra)
    return result


def _video(video_id: str, title: str, channel: str, seconds: int) -> dict[str, Any]:
    return {
        "category": "Videos",
        "resultType": "video",
        "title": title,
        "videoId": video_id,
        "videoType": "MUSIC_VIDEO_TYPE_UGC",
        "artists": [{"name": channel, "id": "UCx"}],
        "duration_seconds": seconds,
        "thumbnails": [{"url": f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg", "width": 400}],
    }


class FakeYTMusic:
    def __init__(self, songs: list[Any], videos: list[Any] | None = None) -> None:
        self.results = {"songs": songs, "videos": videos or []}
        self.queries: list[tuple[str, str | None, int]] = []

    def search(self, query: str, filter: str | None = None, limit: int = 20) -> list[Any]:
        self.queries.append((query, filter, limit))
        return self.results.get(filter or "", [])


DISTRACTORS = [
    _song("live0000001", "Harbor Lights (Live at Red Rocks)", ["Nova Fieldhouse"], 140, "Live"),
    _song("cover000001", "Harbor Lights", ["The Tribute Band"], 128, "Covers Vol. 3"),
    _song("remix000001", "Harbor Lights - Club Remix", ["Nova Fieldhouse"], 139),
    _song("long0000001", "Harbor Lights", ["Nova Fieldhouse"], 200, "Night Ferry (Deluxe)"),
    _song("sped0000001", "Harbor Lights (Sped Up)", ["Nova Fieldhouse"], 136),
    _song("other000001", "Paper Lanterns", ["Nova Fieldhouse"], 137, "Night Ferry"),
]
RIGHT = _song("right000001", "Harbor Lights", ["Nova Fieldhouse"], 138, "Night Ferry")


def test_right_song_beats_live_cover_remix_and_wrong_duration_versions() -> None:
    client = FakeYTMusic([*DISTRACTORS, RIGHT])

    match = matcher.find_match(_track(), client=client)

    assert match.video_id == "right000001"
    assert match.url == "https://music.youtube.com/watch?v=right000001"
    assert match.album == "Night Ferry"
    assert match.duration == 138.0
    assert match.score >= matcher.SONG_THRESHOLD
    assert client.queries == [("Nova Fieldhouse Harbor Lights", "songs", matcher.SEARCH_LIMIT)]


def test_every_distractor_alone_scores_below_the_right_song() -> None:
    track = _track()
    right_score = matcher.score_result(track, RIGHT)

    scores = [matcher.score_result(track, result) for result in DISTRACTORS]

    assert right_score is not None
    assert all(score is None or score < right_score for score in scores)
    assert all(score is None or score < matcher.SONG_THRESHOLD for score in scores)


def test_live_source_prefers_the_live_candidate() -> None:
    track = _track(title="Harbor Lights - Live", duration=140.0)
    client = FakeYTMusic([RIGHT, DISTRACTORS[0]])

    match = matcher.find_match(track, client=client)

    assert match.video_id == "live0000001"


def test_no_trustworthy_candidate_raises_no_match_after_trying_videos() -> None:
    client = FakeYTMusic(DISTRACTORS[1:3], [_video("v1", "Something Else", "Random", 300)])

    with pytest.raises(EngineError) as info:
        matcher.find_match(_track(), client=client)

    assert info.value.code == ErrorCode.NO_MATCH
    assert [q[1] for q in client.queries] == ["songs", "videos"]


def test_video_fallback_strips_artist_prefix_and_official_video_noise() -> None:
    video = _video(
        "vid00000001", "Nova Fieldhouse - Harbor Lights (Official Video)", "NovaVEVO", 139
    )
    client = FakeYTMusic([], [_video("vid0000bad", "Harbor Lights reaction", "Reacts", 600), video])

    match = matcher.find_match(_track(), client=client)

    assert match.video_id == "vid00000001"
    assert match.thumbnail == "https://i.ytimg.com/vi/vid00000001/hqdefault.jpg"


@pytest.mark.parametrize(
    ("source", "candidate", "expected"),
    [
        (200.0, 201.0, 20.0),
        (200.0, 206.5, 15.0),
        (200.0, 210.0, 10.0),
        (200.0, 220.0, 0.0),
        (200.0, 231.0, None),  # > 30 s
        (60.0, 70.0, None),  # > 15 %
        (None, 100.0, 10.0),
        (100.0, None, 10.0),
    ],
)
def test_duration_points(source: float | None, candidate: float | None, expected: object) -> None:
    assert matcher.duration_points(source, candidate) == expected


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("Harbor Lights (feat. Mira Vance)", "harbor lights"),
        ("Harbor Lights [ft. Mira Vance]", "harbor lights"),
        ("Harbor Lights - Remastered 2011", "harbor lights"),
        ("Harbor Lights - 2011 Remaster", "harbor lights"),
        ("Harbor Lights featuring Mira Vance", "harbor lights"),
        ("Café Ñandú", "cafe nandu"),
        ("Rock & Roll", "rock and roll"),
        ("(Intro)", "intro"),
    ],
)
def test_normalize_title(title: str, expected: str) -> None:
    assert matcher.normalize_title(title) == expected


def test_feat_in_source_title_still_matches_plain_candidate() -> None:
    track = _track(
        title="Harbor Lights (feat. Mira Vance)", artists=["Nova Fieldhouse", "Mira Vance"]
    )

    match = matcher.find_match(track, client=FakeYTMusic([RIGHT]))

    assert match.video_id == "right000001"


def test_explicit_source_penalises_the_clean_edit() -> None:
    track = _track(explicit=True)
    clean = _song("clean000001", "Harbor Lights", ["Nova Fieldhouse"], 138, "Night Ferry")
    dirty = _song(
        "dirty000001", "Harbor Lights", ["Nova Fieldhouse"], 138, "Night Ferry", isExplicit=True
    )

    match = matcher.find_match(track, client=FakeYTMusic([clean, dirty]))

    assert match.video_id == "dirty000001"


def test_best_thumbnail_upscales_googleusercontent_urls() -> None:
    thumb = matcher.best_thumbnail(RIGHT["thumbnails"])

    assert thumb == "https://lh3.googleusercontent.com/right000001=w1200-h1200-l90-rj"
    assert matcher.best_thumbnail(None) is None
    assert matcher.best_thumbnail([{"nourl": 1}]) is None


def test_results_without_video_id_or_bad_shapes_are_ignored() -> None:
    broken = [None, "x", _song("", "Harbor Lights", ["Nova Fieldhouse"], 137), RIGHT]

    match = matcher.find_match(_track(), client=FakeYTMusic(broken))

    assert match.video_id == "right000001"


def test_missing_artists_album_and_duration_do_not_crash() -> None:
    bare = {"resultType": "song", "title": "Harbor Lights", "videoId": "bare0000001"}

    assert matcher.score_result(_track(), bare) is None  # no artist info -> not trustworthy


class _FailingClient:
    def __init__(self, message: str) -> None:
        self.message = message

    def search(self, query: str, filter: str | None = None, limit: int = 20) -> list[Any]:
        raise RuntimeError(self.message)


@pytest.mark.parametrize(
    ("message", "code"),
    [
        ("HTTPSConnectionPool: Max retries exceeded (Read timed out)", ErrorCode.NETWORK),
        ("Server returned HTTP 429: Too Many Requests", ErrorCode.RATE_LIMITED),
        ("weird parser failure", ErrorCode.NETWORK),
    ],
)
def test_search_failures_map_to_engine_errors(message: str, code: ErrorCode) -> None:
    with pytest.raises(EngineError) as info:
        matcher.find_match(_track(), client=_FailingClient(message))

    assert info.value.code == code


class FakeLyricsClient:
    def __init__(self, browse_id: str | None, lyrics: object = None, fail: bool = False) -> None:
        self.browse_id = browse_id
        self.lyrics = lyrics
        self.fail = fail

    def get_watch_playlist(self, videoId: str, limit: int = 25) -> dict[str, Any]:  # noqa: N803
        if self.fail:
            raise RuntimeError("network down")
        return {"tracks": [], "lyrics": self.browse_id}

    def get_lyrics(self, browseId: str) -> dict[str, Any]:  # noqa: N803
        return {"lyrics": self.lyrics, "source": "Source: Synthetic", "hasTimestamps": False}


def test_fetch_lyrics_is_best_effort() -> None:
    assert (
        matcher.fetch_lyrics("v", client=FakeLyricsClient("MPLYt_x", "La la\nla ")) == "La la\nla"
    )
    assert matcher.fetch_lyrics("v", client=FakeLyricsClient(None)) is None
    assert matcher.fetch_lyrics("v", client=FakeLyricsClient("MPLYt_x", "   ")) is None
    assert matcher.fetch_lyrics("v", client=FakeLyricsClient("MPLYt_x", fail=True)) is None


def test_default_client_is_one_instance_per_thread(monkeypatch: pytest.MonkeyPatch) -> None:
    created: list[object] = []

    class FakeYT:
        def __init__(self) -> None:
            created.append(self)

    monkeypatch.setattr("ytmusicapi.YTMusic", FakeYT)
    monkeypatch.setattr(matcher, "_local", threading.local())
    seen: list[object] = []

    first = matcher.default_client()
    second = matcher.default_client()
    worker = threading.Thread(target=lambda: seen.append(matcher.default_client()))
    worker.start()
    worker.join()

    assert first is second
    assert seen[0] is not first
    assert len(created) == 2


@pytest.mark.network
def test_network_matches_a_real_creative_commons_song() -> None:
    # Kevin MacLeod (incompetech.com, CC BY) - "Sneaky Snitch", 2:16
    track = _track(title="Sneaky Snitch", artists=["Kevin MacLeod"], album=None, duration=136.6)

    match = matcher.find_match(track)

    assert match.score >= matcher.SONG_THRESHOLD
    assert "Kevin MacLeod" in match.artists


def test_joined_artist_string_matches_separately_listed_artists() -> None:
    # Apple Music returns one "A, B & C" string; YouTube Music lists the artists separately.
    track = _track(artists=["Nova Fieldhouse, Mira Vance & Theo Lark"])
    candidate = _song(
        "joined00001", "Harbor Lights", ["Nova Fieldhouse", "Mira Vance", "Theo Lark"], 138
    )

    match = matcher.find_match(track, client=FakeYTMusic([candidate]))

    assert match.video_id == "joined00001"
    assert matcher.artist_variants(["A & B"]) == ["a and b", "a", "b"]


def test_client_construction_failure_maps_to_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken() -> Any:
        raise ConnectionError("no route to host")

    monkeypatch.setattr(matcher, "default_client", broken)

    with pytest.raises(EngineError) as info:
        matcher.find_match(_track())

    assert info.value.code == ErrorCode.NETWORK
