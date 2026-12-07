"""MusicEngine: Spotify / Deezer / Apple Music -> YouTube Music match -> tagged audio.

The audio never comes from the music service (DRM; Downloady never circumvents it). Its
public metadata is resolved, the song is matched on YouTube Music, downloaded with yt-dlp
as the best audio stream (no re-encode unless MP3 is asked for) and tagged with the
service's metadata, cover and (optionally) lyrics.
"""

from __future__ import annotations

import glob
import logging
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from downloady import organizer
from downloady.engines.base import DownloadContext, EngineError, ProgressUpdate
from downloady.engines.ytdlp_common import (
    ReadOnlyCookiesYoutubeDL,
    base_params,
    make_postprocessor_hook,
    make_progress_hook,
    map_error,
)
from downloady.models import (
    EntryMeta,
    ErrorCode,
    InspectResult,
    JobPhase,
    MediaKind,
    NewLibraryItem,
    Preset,
    Settings,
    TrackMeta,
)
from downloady.music import applemusic, deezer, matcher, spotify, tagger
from downloady.music.http import MusicCollection, Resolved, fetch_bytes
from downloady.sources import detect_platform

log = logging.getLogger("downloady.music")

DURATION_WARN_S = 15.0
MP3_QUALITY_KBPS = "320"
_ACODECS = {".opus": "opus", ".ogg": "vorbis", ".m4a": "aac", ".mp3": "mp3", ".flac": "flac"}

Resolver = Callable[[str], Resolved]
Matcher = Callable[[TrackMeta], matcher.MatchResult]
LyricsFetcher = Callable[[str], "str | None"]
CoverFetcher = Callable[[str], bytes]


@dataclass(frozen=True)
class DownloadedAudio:
    path: Path
    acodec: str | None = None


class AudioDownloader(Protocol):
    def __call__(
        self, url: str, base: Path, ctx: DownloadContext, *, to_mp3: bool
    ) -> DownloadedAudio: ...


_RESOLVERS: Mapping[str, Resolver] = {
    "spotify": spotify.resolve,
    "deezer": deezer.resolve,
    "apple_music": applemusic.resolve,
}


def resolve_url(url: str) -> Resolved:
    """Dispatch a music-service URL to its resolver."""
    platform = "spotify" if url.strip().startswith("spotify:") else detect_platform(url)[0]
    resolver = _RESOLVERS.get(platform)
    if resolver is None:
        raise EngineError(ErrorCode.UNSUPPORTED_URL, f"Not a Spotify/Deezer/Apple Music URL: {url}")
    return resolver(url)


def ytdlp_download_audio(
    url: str, base: Path, ctx: DownloadContext, *, to_mp3: bool
) -> DownloadedAudio:
    """Download ``url`` as audio to ``<base>.<ext>`` with yt-dlp (best stream, no re-encode)."""
    extract: dict[str, Any] = {"key": "FFmpegExtractAudio", "preferredcodec": "best"}
    if to_mp3:
        extract = {**extract, "preferredcodec": "mp3", "preferredquality": MP3_QUALITY_KBPS}
    params = {
        **base_params(ctx.settings),
        "format": "ba/b",
        "outtmpl": {"default": str(base).replace("%", "%%") + ".%(ext)s"},
        "postprocessors": [extract],
        "progress_hooks": [make_progress_hook(ctx)],
        "postprocessor_hooks": [make_postprocessor_hook(ctx)],
    }
    try:
        with ReadOnlyCookiesYoutubeDL(params) as ydl:
            info = ydl.extract_info(url, download=True)
    except Exception as exc:
        raise map_error(exc) from exc
    downloads = info.get("requested_downloads") if isinstance(info, dict) else None
    filepath = downloads[0].get("filepath") if isinstance(downloads, list) and downloads else None
    if not isinstance(filepath, str) or not Path(filepath).is_file():
        raise EngineError(ErrorCode.UNKNOWN, "yt-dlp did not report the downloaded file")
    path = Path(filepath)
    acodec = info.get("acodec") if isinstance(info.get("acodec"), str) else None
    return DownloadedAudio(path=path, acodec=_ACODECS.get(path.suffix.lower(), acodec))


def _year(release_date: str | None) -> int | None:
    if release_date and re.match(r"^\d{4}", release_date):
        year = int(release_date[:4])
        return year if year > 0 else None
    return None


def _safe_id(job_id: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "", job_id)[:48] or "job"


def _entry(track: TrackMeta) -> EntryMeta:
    return EntryMeta(
        url=track.source_url,
        media_id=track.source_id,
        title=track.title,
        artist=", ".join(track.artists),
        duration=track.duration,
        thumbnail=track.cover_url,
        track=track,
    )


class MusicEngine:
    """Engine for music-service URLs (``name = "music"``)."""

    name = "music"

    def __init__(
        self,
        *,
        resolver: Resolver = resolve_url,
        match: Matcher | None = None,
        downloader: AudioDownloader = ytdlp_download_audio,
        lyrics: LyricsFetcher | None = None,
        cover_fetcher: CoverFetcher = fetch_bytes,
    ) -> None:
        self._resolve = resolver
        self._match: Matcher = match or (lambda track: matcher.find_match(track))
        self._download = downloader
        self._lyrics: LyricsFetcher = lyrics or (lambda video_id: matcher.fetch_lyrics(video_id))
        self._fetch_cover = cover_fetcher

    # ------------------------------------------------------------------ inspect

    def inspect(self, url: str, settings: Settings) -> InspectResult:  # noqa: ARG002
        resolved = self._resolve(url)
        platform_name = detect_platform(resolved.source_url)[1]
        if isinstance(resolved, TrackMeta):
            return InspectResult(
                url=url,
                platform=resolved.source,
                platform_name=platform_name,
                engine=self.name,
                kind=MediaKind.MUSIC,
                media_id=resolved.source_id,
                title=resolved.title,
                uploader=", ".join(resolved.artists),
                thumbnail=resolved.cover_url,
                duration=resolved.duration,
                track=resolved,
                suggested_preset=Preset.AUDIO_BEST,
            )
        return self._inspect_collection(url, resolved, platform_name)

    def _inspect_collection(
        self, url: str, collection: MusicCollection, platform_name: str
    ) -> InspectResult:
        if not collection.tracks:
            raise EngineError(ErrorCode.UNAVAILABLE, f"No playable tracks in {collection.title!r}")
        return InspectResult(
            url=url,
            platform=collection.source,
            platform_name=platform_name,
            engine=self.name,
            kind=MediaKind.MUSIC,
            is_collection=True,
            collection_type=collection.collection_type,
            media_id=collection.source_id,
            title=collection.title,
            uploader=collection.owner,
            thumbnail=collection.cover_url,
            entry_count=len(collection.tracks),
            entries=[_entry(track) for track in collection.tracks],
            truncated=collection.truncated,
            suggested_preset=Preset.AUDIO_BEST,
            warnings=list(collection.warnings),
        )

    # ------------------------------------------------------------------ download

    def _track_for(self, ctx: DownloadContext) -> TrackMeta:
        if ctx.entry is not None and ctx.entry.track is not None:
            return ctx.entry.track
        ctx.report(ProgressUpdate(phase=JobPhase.RESOLVING))
        resolved = self._resolve(ctx.url)
        if isinstance(resolved, MusicCollection):
            raise EngineError(
                ErrorCode.UNSUPPORTED_URL, "Collections are downloaded one track per job"
            )
        return resolved

    def download(self, ctx: DownloadContext) -> list[NewLibraryItem]:
        ctx.check_cancelled()
        track = self._track_for(ctx)
        ctx.report(ProgressUpdate(title=track.title, thumbnail=track.cover_url))
        ctx.check_cancelled()
        ctx.report(ProgressUpdate(phase=JobPhase.MATCHING))
        match = self._match(track)
        ctx.report(ProgressUpdate(matched_url=match.url))
        ctx.check_cancelled()
        target = organizer.build_target(
            ctx.settings, MediaKind.MUSIC, self._fields(track, match, ctx)
        )
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise EngineError(ErrorCode.DISK, f"Cannot create {target.parent}: {exc}") from exc
        temp_base = target.parent / f".downloady-{_safe_id(ctx.job_id)}"
        try:
            # Explicit presets win; AUTO (and video presets, meaningless for songs) follow
            # the user's music format. Same rule as presets.resolve_music_preset.
            to_mp3 = ctx.preset is Preset.AUDIO_MP3 or (
                ctx.preset is not Preset.AUDIO_BEST and ctx.settings.music_format == "mp3"
            )
            ctx.report(ProgressUpdate(phase=JobPhase.DOWNLOADING, progress=0.0))
            audio = self._download(match.url, temp_base, ctx, to_mp3=to_mp3)
            ctx.check_cancelled()
            ctx.report(ProgressUpdate(phase=JobPhase.PROCESSING))
            return [self._finish(ctx, track, match, audio, target)]
        finally:
            _cleanup(temp_base)

    @staticmethod
    def _fields(
        track: TrackMeta, match: matcher.MatchResult, ctx: DownloadContext
    ) -> dict[str, object]:
        return {
            "title": track.title,
            "artist": track.artists[0],
            "album": track.album or match.album,
            "album_artist": ", ".join(track.album_artists) or None,
            "track_number": track.track_number,
            "year": _year(track.release_date),
            "playlist": ctx.playlist_title,
            "id": track.source_id,
            "platform": track.source,
        }

    def _finish(
        self,
        ctx: DownloadContext,
        track: TrackMeta,
        match: matcher.MatchResult,
        audio: DownloadedAudio,
        target: Path,
    ) -> NewLibraryItem:
        cover = self._cover(track, match)
        ctx.check_cancelled()
        lyrics = self._lyrics(match.video_id) if ctx.settings.lyrics else None
        ctx.check_cancelled()
        tagger.tag_file(audio.path, track, cover, lyrics, album_fallback=match.album)
        wanted = organizer.claim_path(ctx.job_id, Path(f"{target}{audio.path.suffix.lower()}"))
        try:
            final = organizer.move_no_overwrite(audio.path, wanted, ctx.job_id)
        except OSError as exc:
            raise EngineError(ErrorCode.DISK, f"Cannot move the file into place: {exc}") from exc
        _check_duration(final, track)
        album = track.album or match.album
        return NewLibraryItem(
            kind=MediaKind.MUSIC,
            file_path=str(final),
            title=track.title,
            platform=track.source,
            source_url=track.source_url,
            media_id=track.source_id,
            matched_url=match.url,
            artist=", ".join(track.artists),
            album=album,
            album_artist=", ".join(track.album_artists) or track.artists[0],
            track_number=track.track_number,
            release_year=_year(track.release_date),
            duration=tagger.read_duration(final) or track.duration,
            acodec=audio.acodec,
            thumbnail_path=_save_thumb(ctx, cover),
        )

    def _cover(self, track: TrackMeta, match: matcher.MatchResult) -> bytes | None:
        candidates = [track.cover_url, spotify.cover_fallback(track.cover_url), match.thumbnail]
        for url in dict.fromkeys(c for c in candidates if c):
            try:
                data = self._fetch_cover(url)
            except EngineError as exc:
                log.info("Cover %s not available: %s", url, exc.message)
                continue
            if tagger.sniff_image(data):
                return data
            log.info("Cover %s is not a JPEG/PNG image", url)
        return None


def _cleanup(temp_base: Path) -> None:
    for leftover in temp_base.parent.glob(glob.escape(temp_base.name) + ".*"):
        try:
            leftover.unlink(missing_ok=True)
        except OSError as exc:
            log.warning("Could not remove temporary file %s: %s", leftover, exc)


def _check_duration(path: Path, track: TrackMeta) -> None:
    real = tagger.read_duration(path)
    if real is not None and track.duration and abs(real - track.duration) > DURATION_WARN_S:
        log.warning(
            "Duration mismatch for %s: file %.0f s, %s says %.0f s",
            path.name,
            real,
            track.source,
            track.duration,
        )


def _save_thumb(ctx: DownloadContext, cover: bytes | None) -> str | None:
    mime = tagger.sniff_image(cover)
    if cover is None or mime is None:
        return None
    ext = ".png" if mime == "image/png" else ".jpg"
    path = ctx.thumbs_dir / f"{_safe_id(ctx.job_id)}{ext}"
    try:
        ctx.thumbs_dir.mkdir(parents=True, exist_ok=True)
        path.write_bytes(cover)
    except OSError as exc:
        log.warning("Could not save cover thumbnail: %s", exc)
        return None
    return str(path)
