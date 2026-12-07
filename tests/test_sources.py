from __future__ import annotations

import pytest

from downloady.sources import detect_platform, is_audio_first, is_music_service


@pytest.mark.parametrize(
    ("url", "key"),
    [
        ("https://www.youtube.com/watch?v=aqz-KE-bpKQ", "youtube"),
        ("https://youtu.be/aqz-KE-bpKQ", "youtube"),
        ("https://m.youtube.com/watch?v=x", "youtube"),
        ("https://music.youtube.com/watch?v=x", "youtube_music"),
        ("https://open.spotify.com/track/abc", "spotify"),
        ("https://open.spotify.com/intl-es/album/abc", "spotify"),
        ("https://www.deezer.com/en/track/3135556", "deezer"),
        ("https://link.deezer.com/s/abc", "deezer"),
        ("https://music.apple.com/us/album/x/1440857781", "apple_music"),
        ("https://soundcloud.com/forss/flickermood", "soundcloud"),
        ("https://artist.bandcamp.com/track/x", "bandcamp"),
        ("https://www.tiktok.com/@a/video/1", "tiktok"),
        ("https://x.com/a/status/1", "x"),
        ("https://twitter.com/a/status/1", "x"),
        ("https://www.instagram.com/p/abc/", "instagram"),
        ("https://archive.org/details/Popeye_forPresident", "archive"),
        ("https://example.com/video.mp4", "generic"),
        ("https://notyoutube.com/watch?v=1", "generic"),
        ("https://youtube.com.evil.example/watch", "generic"),
        ("not a url", "generic"),
    ],
)
def test_detect_platform(url: str, key: str) -> None:
    assert detect_platform(url)[0] == key


def test_generic_name_is_host() -> None:
    assert detect_platform("https://www.example.com/a") == ("generic", "example.com")


def test_music_flags() -> None:
    assert is_music_service("spotify")
    assert not is_music_service("youtube")
    assert is_audio_first("soundcloud")
    assert is_audio_first("deezer")
    assert not is_audio_first("youtube")
