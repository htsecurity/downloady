"""Shared data contract.

Everything that crosses a module boundary (engines <-> job manager <-> API <-> UI)
is defined here. The HTTP API serialises these models as JSON (snake_case keys,
datetimes as ISO 8601 UTC strings). See docs/api.md for the REST contract.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


def utcnow() -> datetime:
    return datetime.now(UTC)


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True)


# --------------------------------------------------------------------------- enums


class MediaKind(StrEnum):
    """What a finished file is. Drives the library folder and the UI filters."""

    VIDEO = "video"  # a video file (YouTube, TikTok, Vimeo...)
    MUSIC = "music"  # a song with track metadata (Spotify, Deezer, Apple Music, YT Music...)
    AUDIO = "audio"  # audio extracted from non-music content (podcast, talk, video)
    IMAGE = "image"  # pictures (gallery-dl)
    FILE = "file"  # anything else (direct links)


class Preset(StrEnum):
    """The only way a client chooses quality. Clients never send raw yt-dlp options."""

    AUTO = "auto"  # music services -> AUDIO_BEST as music; everything else -> VIDEO_BEST
    VIDEO_BEST = "video_best"  # best video + best audio, original codecs, never re-encoded
    VIDEO_COMPAT = "video_compat"  # H.264 + AAC in MP4 (<=1080p), plays on any device
    AUDIO_BEST = "audio_best"  # best audio stream, original codec (opus/m4a), no re-encode
    AUDIO_MP3 = "audio_mp3"  # MP3 320 kbps (re-encoded, for old players)


AUDIO_PRESETS: frozenset[Preset] = frozenset({Preset.AUDIO_BEST, Preset.AUDIO_MP3})


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELED = "canceled"
    SKIPPED = "skipped"  # already in the library (dedupe)


ACTIVE_STATUSES: frozenset[JobStatus] = frozenset({JobStatus.QUEUED, JobStatus.RUNNING})
FINISHED_STATUSES: frozenset[JobStatus] = frozenset(
    {JobStatus.COMPLETED, JobStatus.FAILED, JobStatus.CANCELED, JobStatus.SKIPPED}
)


class JobPhase(StrEnum):
    RESOLVING = "resolving"  # reading metadata / expanding a playlist
    MATCHING = "matching"  # finding the audio source for a Spotify/Deezer/Apple track
    DOWNLOADING = "downloading"
    PROCESSING = "processing"  # ffmpeg merge / convert / tagging
    WAITING_CHILDREN = "waiting_children"  # collection parent while its items download
    DONE = "done"


class ErrorCode(StrEnum):
    """Stable, machine-readable failure reasons. The UI translates them."""

    UNSUPPORTED_URL = "unsupported_url"
    INVALID_URL = "invalid_url"
    BOT_CHECK = "bot_check"  # "Sign in to confirm you're not a bot" (VPN / flagged IP)
    LOGIN_REQUIRED = "login_required"  # private / age-restricted / members-only
    GEO_BLOCKED = "geo_blocked"
    UNAVAILABLE = "unavailable"  # removed, private, copyright-claimed
    DRM = "drm"  # DRM-protected: Downloady never circumvents DRM
    NO_MATCH = "no_match"  # no trustworthy audio match for a music-service track
    LIVE_NOT_SUPPORTED = "live_not_supported"
    FFMPEG_MISSING = "ffmpeg_missing"
    NETWORK = "network"
    RATE_LIMITED = "rate_limited"
    DISK = "disk"  # no space / not writable
    CANCELED = "canceled"
    UNKNOWN = "unknown"


Platform = str
"""Lower-case platform key, e.g. "youtube", "youtube_music", "spotify", "deezer",
"apple_music", "soundcloud", "bandcamp", "tiktok", "instagram", "x", "vimeo",
"twitch", "reddit", "generic", "direct". Unknown yt-dlp extractors use their
lower-cased extractor key."""


# --------------------------------------------------------------------------- settings

SUPPORTED_BROWSERS = (
    "none",
    "chrome",
    "firefox",
    "safari",
    "edge",
    "brave",
    "chromium",
    "opera",
    "vivaldi",
)
CookiesBrowser = Literal[
    "none", "chrome", "firefox", "safari", "edge", "brave", "chromium", "opera", "vivaldi"
]
ALLOWED_HEIGHTS = (2160, 1440, 1080, 720, 480, 360)
_LANG_RE = re.compile(r"^[a-z]{2,3}(-[A-Za-z0-9]{2,8})?$")
TEMPLATE_FIELDS = frozenset(
    {
        "title",
        "id",
        "platform",
        "uploader",
        "artist",
        "album",
        "album_artist",
        "track_prefix",
        "year",
        "playlist",
    }
)


def _check_template_fields(value: str) -> None:
    from string import Formatter

    try:
        parsed = list(Formatter().parse(value))
    except ValueError as exc:
        raise ValueError(f"invalid template: {exc}") from exc
    for _literal, name, spec, conversion in parsed:
        if name is None:
            continue
        if name not in TEMPLATE_FIELDS:
            raise ValueError(f"unknown template field {{{name}}}")
        if spec or conversion:
            raise ValueError("template fields do not take format specs")


class PathTemplates(_Model):
    """Folder/file layout inside ``Settings.download_dir``. No extension: it is added.

    Available fields (all are sanitised for the file system before use):
      {title} {id} {platform} {uploader} {artist} {album} {album_artist}
      {track_prefix} -> "07 - " when a track number is known, else ""
      {year} {playlist}
    Missing values fall back to: artist/uploader "Unknown", album "Singles",
    year "0000", playlist "Playlist".
    """

    video: str = "Videos/{platform}/{uploader}/{title} [{id}]"
    music: str = "Music/{album_artist}/{album}/{track_prefix}{title}"
    audio: str = "Audio/{platform}/{uploader}/{title} [{id}]"
    image: str = "Images/{platform}/{uploader}"
    file: str = "Files"

    @field_validator("video", "music", "audio", "image", "file")
    @classmethod
    def _relative(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("template must not be empty")
        if value.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", value):
            raise ValueError("template must be relative to the download folder")
        parts = re.split(r"[\\/]", value)
        if any(part in {"..", "."} for part in parts):
            raise ValueError("template must not contain '.' or '..' segments")
        if any(part.startswith(".") for part in parts):
            raise ValueError("template must not create hidden folders or files")
        if len(value) > 300:
            raise ValueError("template too long")
        _check_template_fields(value)
        return value


class Settings(_Model):
    download_dir: str = Field(description="Absolute path of the library root")
    concurrency: int = Field(default=3, ge=1, le=8)
    default_preset: Preset = Preset.AUTO
    max_height: int | None = Field(default=None, description="Cap video height; None = best")
    video_container: Literal["auto", "mp4", "mkv"] = "auto"
    music_format: Literal["original", "mp3"] = "original"
    subtitles: bool = False
    subtitle_langs: list[str] = Field(default_factory=lambda: ["es", "en"], max_length=10)
    sponsorblock: Literal["off", "mark", "remove"] = "off"
    cookies_from_browser: CookiesBrowser = "none"
    cookies_file: str | None = Field(
        default=None,
        description="Absolute path of a Netscape cookies.txt; used instead of browser cookies",
    )
    lyrics: bool = True
    playlist_m3u: bool = True
    skip_existing: bool = True
    language: Literal["auto", "es", "en"] = "auto"
    templates: PathTemplates = Field(default_factory=PathTemplates)

    @field_validator("max_height")
    @classmethod
    def _height(cls, value: int | None) -> int | None:
        if value is not None and value not in ALLOWED_HEIGHTS:
            raise ValueError(f"max_height must be one of {ALLOWED_HEIGHTS} or null")
        return value

    @field_validator("subtitle_langs")
    @classmethod
    def _langs(cls, value: list[str]) -> list[str]:
        for lang in value:
            if not _LANG_RE.match(lang):
                raise ValueError(f"invalid language code: {lang!r}")
        return value

    @field_validator("cookies_file")
    @classmethod
    def _cookies_file(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        value = value.strip()
        if len(value) > 1024:
            raise ValueError("cookies_file path too long")
        from pathlib import Path

        if not Path(value).expanduser().is_absolute():
            raise ValueError("cookies_file must be an absolute path")
        return value

    @field_validator("download_dir")
    @classmethod
    def _abs_dir(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("download_dir must not be empty")
        return value


# --------------------------------------------------------------------------- requests


class JobOptions(_Model):
    """Per-job overrides of Settings. ``None`` means "use the setting"."""

    max_height: int | None = None
    subtitles: bool | None = None
    sponsorblock: Literal["off", "mark", "remove"] | None = None

    @field_validator("max_height")
    @classmethod
    def _height(cls, value: int | None) -> int | None:
        if value is not None and value not in ALLOWED_HEIGHTS:
            raise ValueError(f"max_height must be one of {ALLOWED_HEIGHTS} or null")
        return value


_URL_MAX = 4096


def _check_url(value: str) -> str:
    value = value.strip()
    if len(value) > _URL_MAX:
        raise ValueError("URL too long")
    if not re.match(r"^https?://[^\s/$.?#][^\s]*$", value, re.IGNORECASE):
        raise ValueError("only http(s) URLs are supported")
    return value


class CreateJobsRequest(_Model):
    urls: list[str] = Field(min_length=1, max_length=50)
    preset: Preset | None = None  # None -> Settings.default_preset
    options: JobOptions = Field(default_factory=JobOptions)

    @field_validator("urls")
    @classmethod
    def _urls(cls, value: list[str]) -> list[str]:
        return [_check_url(url) for url in value]


class InspectRequest(_Model):
    url: str

    @field_validator("url")
    @classmethod
    def _url(cls, value: str) -> str:
        return _check_url(value)


# --------------------------------------------------------------------------- metadata


class TrackMeta(_Model):
    """A song as described by a music service (Spotify, Deezer, Apple Music)."""

    title: str
    artists: list[str] = Field(min_length=1)
    album: str | None = None
    album_artists: list[str] = Field(default_factory=list)
    track_number: int | None = None
    track_total: int | None = None
    disc_number: int | None = None
    release_date: str | None = None  # "YYYY" or "YYYY-MM-DD"
    duration: float | None = None  # seconds
    isrc: str | None = None
    explicit: bool = False
    cover_url: str | None = None
    source: Platform  # "spotify" | "deezer" | "apple_music"
    source_id: str
    source_url: str


class EntryMeta(_Model):
    """One item of a collection (playlist/album/channel), resolved at inspect time."""

    url: str
    media_id: str | None = None
    title: str | None = None
    artist: str | None = None  # artist (music) or uploader (video)
    duration: float | None = None
    thumbnail: str | None = None
    track: TrackMeta | None = None  # set for music-service entries


class InspectResult(_Model):
    url: str
    platform: Platform
    platform_name: str  # human name, e.g. "YouTube", "Spotify"
    engine: str  # "ytdlp" | "music" | "gallery" | "direct"
    kind: MediaKind  # what AUTO would produce
    is_collection: bool = False
    collection_type: Literal["playlist", "album", "channel", "artist", "other"] | None = None
    media_id: str | None = None
    title: str | None = None
    uploader: str | None = None  # uploader / artist / playlist owner
    thumbnail: str | None = None
    duration: float | None = None
    is_live: bool = False
    entry_count: int | None = None
    entries: list[EntryMeta] = Field(default_factory=list)
    truncated: bool = False  # the source only exposed part of the collection
    available_heights: list[int] = Field(default_factory=list)  # single videos only
    track: TrackMeta | None = None  # single music-service track
    suggested_preset: Preset = Preset.VIDEO_BEST
    warnings: list[str] = Field(default_factory=list)  # machine codes, e.g. "truncated_100"


# --------------------------------------------------------------------------- jobs


class Job(_Model):
    id: str
    parent_id: str | None = None
    url: str
    platform: Platform = "generic"
    engine: str | None = None  # set from InspectResult.engine once resolved
    preset: Preset = Preset.AUTO
    options: JobOptions = Field(default_factory=JobOptions)
    status: JobStatus = JobStatus.QUEUED
    phase: JobPhase | None = JobPhase.RESOLVING
    title: str | None = None
    thumbnail: str | None = None  # remote URL while downloading
    kind: MediaKind | None = None
    progress: float = Field(default=0.0, ge=0.0, le=1.0)
    downloaded_bytes: int | None = None
    total_bytes: int | None = None
    speed: float | None = None  # bytes/s
    eta: int | None = None  # seconds
    error: str | None = None  # short English description (the UI shows error_code text)
    error_code: ErrorCode | None = None
    matched_url: str | None = None  # music: the YouTube Music URL that was used
    is_collection: bool = False
    collection_type: str | None = None
    children_total: int = 0
    children_done: int = 0  # completed + skipped
    children_failed: int = 0  # failed + canceled
    truncated: bool = False
    library_item_ids: list[str] = Field(default_factory=list)
    entry: EntryMeta | None = None  # pre-resolved metadata (children of collections)
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)
    finished_at: datetime | None = None


class JobList(_Model):
    items: list[Job]
    total: int


# --------------------------------------------------------------------------- library


class NewLibraryItem(_Model):
    """What an engine returns for every file it produced."""

    kind: MediaKind
    file_path: str  # absolute
    title: str
    platform: Platform
    source_url: str
    media_id: str | None = None
    matched_url: str | None = None
    artist: str | None = None
    album: str | None = None
    album_artist: str | None = None
    track_number: int | None = None
    release_year: int | None = None
    uploader: str | None = None
    duration: float | None = None
    width: int | None = None
    height: int | None = None
    vcodec: str | None = None
    acodec: str | None = None
    thumbnail_path: str | None = None  # absolute path of a local JPEG/PNG/WebP, if any


class LibraryItem(NewLibraryItem):
    id: str
    job_id: str | None = None
    file_size: int = 0
    ext: str = ""
    missing: bool = False  # file was moved/deleted outside Downloady
    created_at: datetime = Field(default_factory=utcnow)


class LibraryList(_Model):
    items: list[LibraryItem]
    total: int


class LibraryFacets(_Model):
    kinds: dict[str, int]
    platforms: dict[str, int]
    total_items: int
    total_size: int


# --------------------------------------------------------------------------- system


class ToolStatus(_Model):
    name: str
    found: bool
    version: str | None = None
    path: str | None = None
    note: str | None = None


class SystemInfo(_Model):
    version: str
    python: str
    platform: str
    yt_dlp: ToolStatus
    ffmpeg: ToolStatus
    ffprobe: ToolStatus
    js_runtime: ToolStatus
    gallery_dl: ToolStatus
    download_dir: str
    download_dir_writable: bool
    can_reveal: bool  # the server can open the OS file manager (false in Docker)
    latest_yt_dlp: str | None = None  # from PyPI, best effort
