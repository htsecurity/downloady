"""Find a music-service track on YouTube Music (unauthenticated ytmusicapi).

Candidates from ``search(filter="songs")`` (then ``filter="videos"`` as a fallback) are
scored 0-100 on title similarity, artist overlap, duration delta and album; versions the
source does not have (live, remix, cover, sped up...) are penalised. Below the threshold
-> ``EngineError(NO_MATCH)``: a wrong song is worse than no song.
"""

from __future__ import annotations

import logging
import re
import threading
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from rapidfuzz import fuzz

from downloady.engines.base import EngineError
from downloady.engines.ytdlp_common import classify_message
from downloady.models import ErrorCode, TrackMeta

log = logging.getLogger("downloady.music.matcher")

SEARCH_LIMIT = 10
SONG_THRESHOLD = 70.0
VIDEO_THRESHOLD = 78.0  # videos carry more noise: be stricter
MIN_TITLE_SIMILARITY = 60.0
MIN_ARTIST_SIMILARITY = 55.0
DURATION_GREAT_S = 3.0
DURATION_SOFT_S = 10.0
DURATION_REJECT_S = 30.0
DURATION_REJECT_RATIO = 0.15
VERSION_PENALTY = 40.0  # a different version is a different recording: below threshold
VIDEO_PENALTY = 5.0
EXPLICIT_PENALTY = 5.0
ALBUM_BONUS = 5.0
THUMB_SIZE = "w1200-h1200"

VERSION_WORDS: tuple[str, ...] = (
    "live",
    "remix",
    "acoustic",
    "instrumental",
    "karaoke",
    "cover",
    "sped up",
    "slowed",
    "8d",
    "nightcore",
    "reverb",
    "a cappella",
    "acapella",
)
_VERSION_RES = tuple(
    (word, re.compile(rf"(?<![a-z0-9]){re.escape(word)}(?![a-z0-9])")) for word in VERSION_WORDS
)
_FEAT_RE = re.compile(r"[\(\[]\s*(feat\.?|ft\.?|featuring|with)\s[^\)\]]*[\)\]]", re.IGNORECASE)
_FEAT_TAIL_RE = re.compile(r"\s(feat\.?|ft\.?|featuring)\s.*$", re.IGNORECASE)
_REMASTER_RE = re.compile(
    r"\s-\s.*\b(remaster(ed)?|mono|stereo|version|edit|mix)\b.*$|\s-\s\d{4}$", re.IGNORECASE
)
_BRACKETS_RE = re.compile(r"[\(\[\{][^\)\]\}]*[\)\]\}]")
_VIDEO_NOISE_RE = re.compile(
    r"\b(official|music|lyric|lyrics|audio|video|visualizer|visualiser|hd|hq|4k|mv|clip)\b",
    re.IGNORECASE,
)
_PUNCT_RE = re.compile(r"[^\w\s]")
_THUMB_SIZE_RE = re.compile(r"=w\d+-h\d+")
_ARTIST_JOIN_RE = re.compile(
    r",\s+|\s+&\s+|\s+(?:feat\.?|ft\.?|featuring|x|with)\s+", re.IGNORECASE
)


@dataclass(frozen=True)
class MatchResult:
    video_id: str
    url: str  # https://music.youtube.com/watch?v=ID
    title: str
    artists: tuple[str, ...]
    album: str | None
    duration: float | None
    thumbnail: str | None
    score: float


class SearchClient(Protocol):
    def search(self, query: str, filter: str | None = None, limit: int = 20) -> list[Any]: ...


_local = threading.local()


def default_client() -> Any:
    """One unauthenticated ``YTMusic`` per thread (it holds a requests session)."""
    client = getattr(_local, "ytmusic", None)
    if client is None:
        from ytmusicapi import YTMusic

        client = YTMusic()
        _local.ytmusic = client
    return client


# --------------------------------------------------------------------------- normalising


def fold(text: str) -> str:
    """Lower-case, accent-free, punctuation-free, single-spaced."""
    decomposed = unicodedata.normalize("NFKD", text)
    plain = "".join(ch for ch in decomposed if not unicodedata.combining(ch)).casefold()
    plain = plain.replace("&", " and ")
    return " ".join(_PUNCT_RE.sub(" ", plain).split())


def normalize_title(title: str) -> str:
    """Strip "(feat. X)", "- Remastered 2011", bracketed notes; then fold."""
    text = _FEAT_RE.sub(" ", title)
    text = _REMASTER_RE.sub("", text)
    text = _BRACKETS_RE.sub(" ", text)
    text = _FEAT_TAIL_RE.sub("", text)
    return fold(text) or fold(title)


def normalize_artist(name: str) -> str:
    text = re.sub(r"\s-\stopic$", "", name.strip(), flags=re.IGNORECASE)
    text = re.sub(r"vevo$", "", text, flags=re.IGNORECASE)
    return fold(text)


def version_tags(text: str) -> set[str]:
    folded = fold(text)
    return {word for word, pattern in _VERSION_RES if pattern.search(folded)}


def _width(thumbnail: dict[str, Any]) -> int:
    width = thumbnail.get("width")
    return width if isinstance(width, int) else 0


def best_thumbnail(thumbnails: object) -> str | None:
    if not isinstance(thumbnails, list):
        return None
    valid = [t for t in thumbnails if isinstance(t, dict) and isinstance(t.get("url"), str)]
    if not valid:
        return None
    largest = max(valid, key=_width)
    url = str(largest["url"])
    return _THUMB_SIZE_RE.sub(f"={THUMB_SIZE}", url) if "googleusercontent" in url else url


# --------------------------------------------------------------------------- scoring


def _candidate_artists(result: dict[str, Any]) -> list[str]:
    artists = result.get("artists")
    if not isinstance(artists, list):
        return []
    return [str(a["name"]) for a in artists if isinstance(a, dict) and a.get("name")]


def _title_for_compare(result: dict[str, Any], source_artists: Sequence[str]) -> str:
    title = str(result.get("title") or "")
    if result.get("resultType") != "video":
        return normalize_title(title)
    for artist in source_artists:  # "Artist - Title (Official Video)"
        title = re.sub(rf"^\s*{re.escape(artist)}\s*[-–—:|]\s*", "", title, flags=re.IGNORECASE)
    return normalize_title(_VIDEO_NOISE_RE.sub(" ", title))


def title_similarity(track: TrackMeta, result: dict[str, Any]) -> float:
    source = normalize_title(track.title)
    candidate = _title_for_compare(result, track.artists)
    if not source or not candidate:
        return 0.0
    return max(fuzz.ratio(source, candidate), fuzz.token_sort_ratio(source, candidate))


def artist_variants(names: Sequence[str]) -> list[str]:
    """Each name plus its parts when a service joins several artists in one string
    ("A, B & C" on Apple Music). Used for matching only, never for tags."""
    variants: list[str] = []
    for name in names:
        variants.append(name)
        variants.extend(part for part in _ARTIST_JOIN_RE.split(name) if part.strip())
    return list(dict.fromkeys(normalize_artist(v) for v in variants if normalize_artist(v)))


def artist_similarity(track: TrackMeta, result: dict[str, Any]) -> float:
    candidates = [normalize_artist(a) for a in _candidate_artists(result)]
    sources = artist_variants(track.artists)
    best = 0.0
    for source in sources:
        for candidate in candidates:
            best = max(best, fuzz.token_sort_ratio(source, candidate))
    if result.get("resultType") == "video":  # artist often only appears in the video title
        title = fold(str(result.get("title") or ""))
        if any(src and re.search(rf"\b{re.escape(src)}\b", title) for src in sources):
            best = 100.0
    return best


def duration_points(source: float | None, candidate: float | None) -> float | None:
    """0-20 points; ``None`` = reject (off by > 30 s or > 15 %)."""
    if not source or not candidate:
        return 10.0
    delta = abs(source - candidate)
    if delta > DURATION_REJECT_S or delta > source * DURATION_REJECT_RATIO:
        return None
    if delta <= DURATION_GREAT_S:
        return 20.0
    if delta <= DURATION_SOFT_S:
        return 20.0 - (delta - DURATION_GREAT_S) * (10.0 / (DURATION_SOFT_S - DURATION_GREAT_S))
    return 10.0 - (delta - DURATION_SOFT_S)  # heavy penalty: down to -10 at 30 s


def _penalties(track: TrackMeta, result: dict[str, Any]) -> float:
    source_tags = version_tags(f"{track.title} {track.album or ''}")
    album = result.get("album")
    album_name = str(album.get("name") or "") if isinstance(album, dict) else ""
    candidate_tags = version_tags(f"{result.get('title') or ''} {album_name}")
    penalty = VERSION_PENALTY * len(candidate_tags - source_tags)
    penalty += VERSION_PENALTY * len(source_tags - candidate_tags)
    if result.get("resultType") == "video":
        penalty += VIDEO_PENALTY
    explicit = result.get("isExplicit")
    if isinstance(explicit, bool) and track.explicit and not explicit:
        penalty += EXPLICIT_PENALTY  # probably the clean edit
    return penalty


def _album_bonus(track: TrackMeta, result: dict[str, Any]) -> float:
    album = result.get("album")
    name = album.get("name") if isinstance(album, dict) else None
    if not track.album or not isinstance(name, str) or not name:
        return 0.0
    similar = fuzz.token_sort_ratio(normalize_title(track.album), normalize_title(name))
    return ALBUM_BONUS if similar >= 85 else 0.0


def _seconds(result: dict[str, Any]) -> float | None:
    value = result.get("duration_seconds")
    if isinstance(value, int | float) and not isinstance(value, bool) and value > 0:
        return float(value)
    return None


def score_result(track: TrackMeta, result: dict[str, Any]) -> float | None:
    """0-100, or ``None`` when the candidate is rejected outright."""
    if not isinstance(result.get("videoId"), str) or not result.get("videoId"):
        return None
    duration = duration_points(track.duration, _seconds(result))
    if duration is None:
        return None
    title = title_similarity(track, result)
    artist = artist_similarity(track, result)
    if title < MIN_TITLE_SIMILARITY or artist < MIN_ARTIST_SIMILARITY:
        return None
    raw = 0.45 * title + 0.35 * artist + duration + _album_bonus(track, result)
    return round(max(0.0, min(100.0, raw) - _penalties(track, result)), 2)


def to_match(result: dict[str, Any], score: float) -> MatchResult:
    video_id = str(result["videoId"])
    album = result.get("album")
    return MatchResult(
        video_id=video_id,
        url=f"https://music.youtube.com/watch?v={video_id}",
        title=str(result.get("title") or ""),
        artists=tuple(_candidate_artists(result)),
        album=str(album["name"]) if isinstance(album, dict) and album.get("name") else None,
        duration=_seconds(result),
        thumbnail=best_thumbnail(result.get("thumbnails")),
        score=score,
    )


def pick_best(
    track: TrackMeta, results: Sequence[object], threshold: float
) -> tuple[MatchResult | None, float]:
    """The best candidate above ``threshold`` (first wins ties) and the best score seen."""
    best: tuple[float, dict[str, Any]] | None = None
    for result in results:
        if not isinstance(result, dict):
            continue
        score = score_result(track, result)
        if score is not None and (best is None or score > best[0]):
            best = (score, result)
    if best is None:
        return None, 0.0
    if best[0] < threshold:
        return None, best[0]
    return to_match(best[1], best[0]), best[0]


# --------------------------------------------------------------------------- searching


def build_query(track: TrackMeta) -> str:
    title = _FEAT_RE.sub(" ", track.title)
    return " ".join(f"{' '.join(track.artists[:2])} {title}".split())


def _search(client: SearchClient, query: str, kind: str) -> list[Any]:
    try:
        results = client.search(query, filter=kind, limit=SEARCH_LIMIT)
    except Exception as exc:
        code = classify_message(str(exc))
        code = code if code is not ErrorCode.UNKNOWN else ErrorCode.NETWORK
        raise EngineError(code, f"YouTube Music search failed: {exc}") from exc
    return list(results[:SEARCH_LIMIT]) if isinstance(results, list) else []


def _guarded_default_client() -> Any:
    try:
        return default_client()
    except Exception as exc:
        raise EngineError(ErrorCode.NETWORK, f"YouTube Music is not reachable: {exc}") from exc


def find_match(track: TrackMeta, *, client: SearchClient | None = None) -> MatchResult:
    """Best YouTube Music match for ``track`` or ``EngineError(NO_MATCH)``."""
    search_client: SearchClient = client if client is not None else _guarded_default_client()
    query = build_query(track)
    match, best_song = pick_best(track, _search(search_client, query, "songs"), SONG_THRESHOLD)
    if match:
        log.info("Matched %r -> %s (score %.1f)", track.title, match.url, match.score)
        return match
    match, best_video = pick_best(track, _search(search_client, query, "videos"), VIDEO_THRESHOLD)
    if match:
        log.info("Matched %r -> video %s (score %.1f)", track.title, match.url, match.score)
        return match
    best = max(best_song, best_video)
    raise EngineError(
        ErrorCode.NO_MATCH,
        f"No trustworthy YouTube Music match for {track.artists[0]} - {track.title} "
        f"(best score {best:.0f} < {SONG_THRESHOLD:.0f})",
    )


def fetch_lyrics(video_id: str, *, client: Any | None = None) -> str | None:
    """Plain lyrics from YouTube Music, best effort: never raises."""
    try:
        yt = client if client is not None else default_client()
        watch = yt.get_watch_playlist(videoId=video_id, limit=1)
        browse_id = watch.get("lyrics") if isinstance(watch, dict) else None
        if not browse_id:
            return None
        lyrics = yt.get_lyrics(browse_id)
        text = lyrics.get("lyrics") if isinstance(lyrics, dict) else None
        return text.strip() or None if isinstance(text, str) else None
    except Exception as exc:  # lyrics are optional: never fail a download for them
        log.info("Lyrics unavailable for %s: %s", video_id, exc)
        return None
