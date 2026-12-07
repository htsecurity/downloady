"""Recognise where a URL comes from (for the UI chip, AUTO preset and routing)."""

from __future__ import annotations

from urllib.parse import urlsplit

from downloady.models import Platform

# platform key -> (human name, registrable domains). A host matches a domain when it is
# equal to it or ends with "." + domain, so "notyoutube.com" never matches "youtube.com".
_PLATFORMS: tuple[tuple[Platform, str, tuple[str, ...]], ...] = (
    ("youtube_music", "YouTube Music", ("music.youtube.com",)),
    ("youtube", "YouTube", ("youtube.com", "youtu.be", "youtube-nocookie.com")),
    ("spotify", "Spotify", ("open.spotify.com", "play.spotify.com", "spotify.link")),
    ("deezer", "Deezer", ("deezer.com", "link.deezer.com", "deezer.page.link", "dzr.page.link")),
    ("apple_music", "Apple Music", ("music.apple.com", "itunes.apple.com")),
    ("soundcloud", "SoundCloud", ("soundcloud.com", "snd.sc")),
    ("bandcamp", "Bandcamp", ("bandcamp.com",)),
    ("mixcloud", "Mixcloud", ("mixcloud.com",)),
    ("audiomack", "Audiomack", ("audiomack.com",)),
    ("tiktok", "TikTok", ("tiktok.com",)),
    ("instagram", "Instagram", ("instagram.com",)),
    ("x", "X (Twitter)", ("twitter.com", "x.com")),
    ("facebook", "Facebook", ("facebook.com", "fb.watch")),
    ("threads", "Threads", ("threads.net", "threads.com")),
    ("bluesky", "Bluesky", ("bsky.app",)),
    ("reddit", "Reddit", ("reddit.com", "redd.it")),
    ("vimeo", "Vimeo", ("vimeo.com",)),
    ("twitch", "Twitch", ("twitch.tv",)),
    ("dailymotion", "Dailymotion", ("dailymotion.com", "dai.ly")),
    ("pinterest", "Pinterest", ("pinterest.com", "pin.it")),
    ("tumblr", "Tumblr", ("tumblr.com",)),
    ("bilibili", "Bilibili", ("bilibili.com", "b23.tv")),
    ("archive", "Internet Archive", ("archive.org",)),
    ("kick", "Kick", ("kick.com",)),
    ("rumble", "Rumble", ("rumble.com",)),
)

# Music services whose audio is DRM-protected: Downloady reads their public metadata and
# matches the song on YouTube Music.
MUSIC_SERVICES: frozenset[Platform] = frozenset({"spotify", "deezer", "apple_music"})
# Platforms where AUTO means "audio, organised as music".
AUDIO_FIRST: frozenset[Platform] = frozenset(
    {"youtube_music", "soundcloud", "bandcamp", "mixcloud", "audiomack"}
)


def _host(url: str) -> str:
    try:
        host = urlsplit(url.strip()).hostname or ""
    except ValueError:
        return ""
    return host.lower().rstrip(".")


def _matches(host: str, domain: str) -> bool:
    return host == domain or host.endswith("." + domain)


def detect_platform(url: str) -> tuple[Platform, str]:
    """Return ``(platform_key, human_name)``; unknown sites are ``("generic", host)``."""
    host = _host(url)
    if not host:
        return "generic", "Web"
    for key, name, domains in _PLATFORMS:
        if any(_matches(host, domain) for domain in domains):
            return key, name
    bare = host.removeprefix("www.").removeprefix("m.")
    return "generic", bare or "Web"


def is_music_service(platform: Platform) -> bool:
    return platform in MUSIC_SERVICES


def is_audio_first(platform: Platform) -> bool:
    return platform in AUDIO_FIRST or platform in MUSIC_SERVICES
