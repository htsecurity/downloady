"""YtDlpEngine: YouTube and the 1800+ other sites yt-dlp supports."""

from __future__ import annotations

import logging
import os
import re
import threading
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import httpx
from yt_dlp.postprocessor import get_postprocessor
from yt_dlp.utils import MEDIA_EXTENSIONS

from downloady.engines.base import DownloadContext, EngineError, JobCancelledError, ProgressUpdate
from downloady.engines.presets import build_ytdlp_options
from downloady.engines.ytdlp_common import (
    ReadOnlyCookiesYoutubeDL,
    base_params,
    make_postprocessor_hook,
    make_progress_hook,
    map_error,
)
from downloady.models import (
    AUDIO_PRESETS,
    EntryMeta,
    ErrorCode,
    InspectResult,
    JobPhase,
    MediaKind,
    NewLibraryItem,
    Platform,
    Preset,
    Settings,
)
from downloady.organizer import (
    build_target,
    claim_path,
    has_leftovers,
    prune_empty_dirs,
    sanitize_component,
)
from downloady.sources import detect_platform, is_audio_first

log = logging.getLogger("downloady.engines.ytdlp")

MAX_ENTRIES = 2000
TRUNCATED_WARNING = "truncated_limit"
THUMB_MAX_BYTES = 5 * 1024 * 1024
THUMB_TIMEOUT = 10.0
_COLLECTION_TYPES = frozenset({"playlist", "multi_video"})
_URL_TYPES = frozenset({"url", "url_transparent"})
# Flat entries that are themselves collections (YouTube channel tabs, SoundCloud sets,
# Bandcamp albums on an artist page...): expanded one level.
_NESTED_IE = re.compile(r"(tab|playlist|channel|album|set|sets|user|artist)$", re.IGNORECASE)
_CHANNEL_URL = re.compile(r"/(@[^/?#]+|channel/|c/|user/)", re.IGNORECASE)
_EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
_AUDIO_EXTS = frozenset(MEDIA_EXTENSIONS.audio)
_MEDIA_EXTS = frozenset((*MEDIA_EXTENSIONS.video, *MEDIA_EXTENSIONS.audio))
_IMAGE_TYPES: Mapping[str, str] = {
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/gif": ".gif",
    "image/avif": ".avif",
}
_FINAL_ACODEC = {"mp3": "mp3", "flac": "flac", "opus": "opus"}

CollectionType = Literal["playlist", "album", "channel", "artist", "other"]
YoutubeDLFactory = Callable[[dict[str, Any]], Any]
ThumbnailSaver = Callable[[str | None, Path, str], str | None]


# --------------------------------------------------------------------------- engine


class YtDlpEngine:
    """Inspect and download with yt-dlp. ``ydl_factory`` / ``thumbnail_saver`` are seams
    for tests; production uses ``ReadOnlyCookiesYoutubeDL`` and :func:`save_thumbnail`."""

    name = "ytdlp"

    def __init__(
        self,
        ydl_factory: YoutubeDLFactory | None = None,
        thumbnail_saver: ThumbnailSaver | None = None,
    ) -> None:
        self._factory: YoutubeDLFactory = ydl_factory or ReadOnlyCookiesYoutubeDL
        self._save_thumbnail: ThumbnailSaver = thumbnail_saver or save_thumbnail

    # ------------------------------------------------------------------ inspect

    def inspect(self, url: str, settings: Settings) -> InspectResult:
        params = {
            **base_params(settings),
            "extract_flat": "in_playlist",
            "playlistend": MAX_ENTRIES + 1,
            "skip_download": True,
        }
        try:
            with self._factory(params) as ydl:
                info = _extract(ydl, url)
                platform, platform_name = _platform(url, info)
                if _is_collection(info):
                    return _collection_result(ydl, info, url, platform, platform_name)
                if not _is_media_info(info):
                    raise EngineError(ErrorCode.UNSUPPORTED_URL, "Not a video or audio file")
                return _single_result(info, url, platform, platform_name)
        except Exception as exc:
            raise map_error(exc) from exc

    # ------------------------------------------------------------------ download

    def download(self, ctx: DownloadContext) -> list[NewLibraryItem]:
        ctx.check_cancelled()
        ctx.report(ProgressUpdate(phase=JobPhase.RESOLVING))
        state = _DownloadState()
        params = {
            **base_params(ctx.settings),
            "extract_flat": "in_playlist",
            # The tracker goes first: the other hook raises on cancel.
            "postprocessor_hooks": [state.on_postprocess, make_postprocessor_hook(ctx)],
        }
        try:
            with self._factory(params) as ydl:
                return self._download(ydl, ctx, state)
        except Exception as exc:
            error = map_error(exc)
            cancelled = error.code is ErrorCode.CANCELED or ctx.cancel_event.is_set()
            if state.target is not None:
                cleanup_leftovers(
                    state.target,
                    state.existing,
                    ctx.settings,
                    keep_partials=state.resumable and not cancelled,
                    created=state.created,
                )
            if cancelled and not isinstance(error, JobCancelledError):
                raise JobCancelledError from exc
            if error is exc:
                raise
            raise error from exc

    def _download(
        self, ydl: Any, ctx: DownloadContext, state: _DownloadState
    ) -> list[NewLibraryItem]:
        info = _resolve_single(ydl, ctx)
        platform, _name = _platform(ctx.url, info)
        if _is_live(info):
            raise EngineError(ErrorCode.LIVE_NOT_SUPPORTED, "Live streams cannot be downloaded")
        preset, kind, is_music = plan_download(ctx.preset, info, platform)
        ctx.report(
            ProgressUpdate(
                phase=JobPhase.DOWNLOADING,
                title=_str(info.get("title")) or (ctx.entry.title if ctx.entry else None),
                thumbnail=_thumbnail_url(info),
            )
        )
        apply_options(
            ydl, build_ytdlp_options(preset, ctx.options, ctx.settings, is_music=is_music)
        )
        fields = template_fields(info, platform, kind, ctx.playlist_title)
        media_id = _str(info.get("id"))
        target = claim_target(ctx.job_id, build_target(ctx.settings, kind, fields), media_id)
        state.target, state.existing = target, _snapshot(target)
        state.resumable = names_media(target, media_id)
        ydl.params["outtmpl"]["default"] = _escape_template(str(target)) + ".%(ext)s"
        ydl.add_progress_hook(state.on_progress)  # first: the next hook raises on cancel
        ydl.add_progress_hook(_lazy_progress_hook(ctx, preset, info))
        ctx.check_cancelled()
        # Drop what the metadata pass added (requested_formats, filepath...), exactly like
        # ``--load-info-json``: re-processing a processed dict with another format
        # selector otherwise merges the step-1 formats.
        clean = ydl.sanitize_info(info, remove_private_keys=True)
        result = ydl.process_ie_result(clean, download=True)
        path = final_path(result, ctx.settings)
        thumb = self._save_thumbnail(_thumbnail_url(info), ctx.thumbs_dir, ctx.job_id)
        item = library_item(result, path, kind, preset, platform, ctx.url, fields, thumb)
        ctx.report(ProgressUpdate(phase=JobPhase.DONE, progress=1.0))
        return [item]


class _DownloadState:
    """What the failure/cancel cleanup needs: the target (once chosen), the names that
    existed before, whether a retry can resume this target's partial files, and every
    file yt-dlp reported writing for THIS job."""

    def __init__(self) -> None:
        self.target: Path | None = None
        self.existing: frozenset[str] = frozenset()
        self.resumable = False
        self._created: set[str] = set()
        self._lock = threading.Lock()  # hooks may run on yt-dlp worker threads

    @property
    def created(self) -> frozenset[str]:
        with self._lock:
            return frozenset(self._created)

    def _add(self, paths: Iterable[object]) -> None:
        with self._lock:
            self._created.update(str(p) for p in paths if isinstance(p, str | Path) and p)

    def on_progress(self, status: Mapping[str, Any]) -> None:
        """yt-dlp ``progress_hooks``: the file being downloaded and its ``.part``."""
        self._add([status.get("filename"), status.get("tmpfilename")])

    def on_postprocess(self, status: Mapping[str, Any]) -> None:
        """yt-dlp ``postprocessor_hooks``: thumbnails, subtitles, formats to merge..."""
        info = status.get("info_dict")
        if isinstance(info, Mapping):
            self._add(reported_files(info))


def reported_files(info: Mapping[str, Any]) -> list[object]:
    """Every file path an info dict says yt-dlp wrote or will write."""
    found: list[object] = [info.get("filepath")]
    merge = info.get("__files_to_merge")
    if isinstance(merge, list):
        found += merge
    move = info.get("__files_to_move")
    if isinstance(move, Mapping):
        found += [*move.keys(), *move.values()]
    subtitles = info.get("requested_subtitles")
    entries = [
        *(info.get("thumbnails") or []),
        *(subtitles.values() if isinstance(subtitles, Mapping) else []),
        *(info.get("requested_downloads") or []),
    ]
    found += [e.get("filepath") for e in entries if isinstance(e, Mapping)]
    return found


# --------------------------------------------------------------------------- inspect helpers


def _extract(ydl: Any, url: str) -> dict[str, Any]:
    info = ydl.extract_info(url, download=False)
    if not isinstance(info, dict):
        raise EngineError(ErrorCode.UNAVAILABLE, "No information could be extracted")
    return info


def _is_collection(info: Mapping[str, Any]) -> bool:
    return info.get("_type") in _COLLECTION_TYPES


def _platform(url: str, info: Mapping[str, Any]) -> tuple[Platform, str]:
    """Known sites by domain; unknown sites use the lower-cased yt-dlp extractor key."""
    platform, name = detect_platform(url)
    extractor = _str(info.get("extractor_key")) or _str(info.get("ie_key"))
    if platform == "generic" and extractor and extractor.lower() != "generic":
        return extractor.lower(), name
    return platform, name


def _single_result(
    info: Mapping[str, Any], url: str, platform: Platform, platform_name: str
) -> InspectResult:
    kind, preset = auto_choice(info, platform)
    return InspectResult(
        url=url,
        platform=platform,
        platform_name=platform_name,
        engine=YtDlpEngine.name,
        kind=kind,
        media_id=_str(info.get("id")),
        title=_str(info.get("title")),
        uploader=_uploader(info),
        thumbnail=_thumbnail_url(info),
        duration=_float(info.get("duration")),
        is_live=_is_live(info),
        available_heights=available_heights(info),
        suggested_preset=preset,
    )


def _collection_result(
    ydl: Any, info: Mapping[str, Any], url: str, platform: Platform, platform_name: str
) -> InspectResult:
    entries, truncated, nested = collect_entries(ydl, info, url)
    if not entries:
        raise EngineError(ErrorCode.UNAVAILABLE, "This collection has no downloadable items")
    if is_audio_first(platform):
        kind, preset = MediaKind.MUSIC, Preset.AUDIO_BEST
    elif _all_audio_only(info):
        kind, preset = MediaKind.AUDIO, Preset.AUDIO_BEST
    else:
        kind, preset = MediaKind.VIDEO, Preset.VIDEO_BEST
    return InspectResult(
        url=url,
        platform=platform,
        platform_name=platform_name,
        engine=YtDlpEngine.name,
        kind=kind,
        is_collection=True,
        collection_type=collection_type(info, url, nested=nested),
        media_id=_str(info.get("id")),
        title=_str(info.get("title")),
        uploader=_uploader(info),
        thumbnail=_thumbnail_url(info),
        entry_count=len(entries),
        entries=entries,
        truncated=truncated,
        suggested_preset=preset,
        warnings=[TRUNCATED_WARNING] if truncated else [],
    )


def collect_entries(
    ydl: Any, info: Mapping[str, Any], url: str
) -> tuple[list[EntryMeta], bool, bool]:
    """Entries of a collection, nested collections expanded one level, capped at
    ``MAX_ENTRIES``. Returns ``(entries, truncated, expanded_nested)``."""
    entries: list[EntryMeta] = []
    nested = False
    for raw in _raw_entries(info):
        home, children = _home(info, url), [raw]
        if is_nested_collection(raw):
            nested = True
            home, children = _expand_nested(ydl, raw, home)
        for child in children:
            entry = entry_meta(child, home)
            if entry is not None:
                entries.append(entry)
            if len(entries) > MAX_ENTRIES:
                return entries[:MAX_ENTRIES], True, nested
    count = info.get("playlist_count")
    truncated = isinstance(count, int) and count > MAX_ENTRIES
    return entries, truncated, nested


@dataclass(frozen=True)
class _Home:
    """The collection an entry was listed in: its URL and every alias of it."""

    url: str
    aliases: frozenset[str]


def _home(info: Mapping[str, Any], url: str) -> _Home:
    aliases = {url, _str(info.get("webpage_url")), _str(info.get("original_url"))}
    return _Home(url=url, aliases=frozenset(a for a in aliases if a))


def _raw_entries(info: Mapping[str, Any]) -> Iterator[Mapping[str, Any]]:
    for raw in info.get("entries") or []:
        if isinstance(raw, Mapping):
            yield raw


def is_nested_collection(raw: Mapping[str, Any]) -> bool:
    if raw.get("_type") in _COLLECTION_TYPES:
        return True
    if raw.get("_type") not in _URL_TYPES or raw.get("duration"):
        return False
    return bool(_NESTED_IE.search(_str(raw.get("ie_key")) or ""))


def _expand_nested(
    ydl: Any, raw: Mapping[str, Any], parent: _Home
) -> tuple[_Home, list[Mapping[str, Any]]]:
    """Entries of a nested collection. Failures (e.g. an empty channel tab) are skipped."""
    if raw.get("_type") in _COLLECTION_TYPES:
        home_url = _str(raw.get("webpage_url")) or parent.url
        return _home(raw, home_url), list(_raw_entries(raw))
    url = _str(raw.get("url"))
    if not url:
        return parent, []
    try:
        sub = _extract(ydl, url)
    except Exception as exc:  # one broken tab must not hide the others
        log.info("Skipping nested collection %s: %s", url, map_error(exc).message)
        return parent, []
    if _is_collection(sub):
        return _home(sub, url), list(_raw_entries(sub))
    return parent, [sub]


def entry_meta(raw: Mapping[str, Any], home: _Home) -> EntryMeta | None:
    url = _entry_url(raw, home)
    if url is None:
        return None
    return EntryMeta(
        url=url,
        media_id=_str(raw.get("id")),
        title=_str(raw.get("track")) or _str(raw.get("title")),
        artist=_artist(raw) or _uploader(raw),
        duration=_float(raw.get("duration")),
        thumbnail=_thumbnail_url(raw),
    )


def _entry_url(raw: Mapping[str, Any], home: _Home) -> str | None:
    """URL a child job downloads. Stubs point at their own page. Full inline entries
    without a page of their own (archive.org files report the item page) use the
    collection URL: ``download()`` then picks the entry by ``EntryMeta.media_id``.
    Their ``url`` is a raw media link and would lose all metadata."""
    if raw.get("_type") in _URL_TYPES:
        for key in ("url", "webpage_url"):
            value = _str(raw.get(key))
            if value and value.startswith(("http://", "https://")):
                return value
        return None
    for key in ("webpage_url", "original_url"):
        value = _str(raw.get(key))
        if value and value.startswith(("http://", "https://")) and value not in home.aliases:
            return value
    return home.url if _str(raw.get("id")) else None


def collection_type(info: Mapping[str, Any], url: str, *, nested: bool) -> CollectionType:
    extractor = (_str(info.get("extractor_key")) or "").lower()
    channel_id = _str(info.get("channel_id"))
    if nested or _CHANNEL_URL.search(url) or (channel_id and channel_id == _str(info.get("id"))):
        return "channel"
    if info.get("album") or "album" in extractor:
        return "album"
    return "playlist"


def _all_audio_only(info: Mapping[str, Any]) -> bool:
    """True when every inline entry has formats and none of them has video."""
    full = [raw for raw in _raw_entries(info) if raw.get("formats")]
    return bool(full) and not any(has_video(raw) for raw in full)


# --------------------------------------------------------------------------- classification


def _format_has_video(fmt: Mapping[str, Any]) -> bool:
    vcodec = fmt.get("vcodec")
    if vcodec == "none":
        return False
    if vcodec:
        return True
    if _positive(fmt.get("height")) or _positive(fmt.get("width")):
        return True
    # yt-dlp fills ``video_ext`` with the file extension when the codec is unknown, so it
    # proves nothing. Unknown codec (archive.org, direct links): decide by extension.
    return str(fmt.get("ext") or "").lower() not in _AUDIO_EXTS


def has_video(info: Mapping[str, Any]) -> bool:
    formats = info.get("formats") or [info]
    return any(_format_has_video(fmt) for fmt in formats if isinstance(fmt, Mapping))


def available_heights(info: Mapping[str, Any]) -> list[int]:
    heights = {
        int(fmt["height"])
        for fmt in info.get("formats") or []
        if isinstance(fmt, Mapping)
        and _format_has_video(fmt)
        and isinstance(fmt.get("height"), int | float)
        and fmt["height"] > 0
    }
    return sorted(heights, reverse=True)


def is_song(info: Mapping[str, Any], platform: Platform) -> bool:
    """Audio-first platforms, or YouTube items carrying YouTube Music track metadata."""
    if is_audio_first(platform):
        return True
    extractor = (_str(info.get("extractor_key")) or _str(info.get("extractor")) or "").lower()
    return extractor.startswith("youtube") and bool(info.get("track")) and bool(_artist(info))


def auto_choice(info: Mapping[str, Any], platform: Platform) -> tuple[MediaKind, Preset]:
    if is_song(info, platform):
        return MediaKind.MUSIC, Preset.AUDIO_BEST
    if not has_video(info):
        return MediaKind.AUDIO, Preset.AUDIO_BEST
    return MediaKind.VIDEO, Preset.VIDEO_BEST


def plan_download(
    preset: Preset, info: Mapping[str, Any], platform: Platform
) -> tuple[Preset, MediaKind, bool]:
    """``(concrete preset, kind, is_music)``. ``is_music`` (music_format applies) only
    when AUTO chose music: an explicit preset is honoured as is."""
    if preset is Preset.AUTO:
        kind, concrete = auto_choice(info, platform)
        return concrete, kind, kind is MediaKind.MUSIC
    if preset in AUDIO_PRESETS:
        kind = MediaKind.MUSIC if is_song(info, platform) else MediaKind.AUDIO
        return preset, kind, False
    return preset, MediaKind.VIDEO, False


def _is_live(info: Mapping[str, Any]) -> bool:
    return info.get("is_live") is True or info.get("live_status") == "is_live"


# --------------------------------------------------------------------------- download helpers


def _resolve_single(ydl: Any, ctx: DownloadContext) -> dict[str, Any]:
    """Extract ONE item. If the URL still yields a collection, pick the entry matching
    ``ctx.entry.media_id`` (or the only entry)."""
    info = _extract(ydl, ctx.url)
    for _level in range(2):
        if not _is_collection(info):
            return info
        entry = _pick_entry(info, ctx)
        if entry is None:
            raise EngineError(
                ErrorCode.UNSUPPORTED_URL, "This URL is a collection: add it as a playlist"
            )
        url = _str(entry.get("url"))
        info = _extract(ydl, url) if entry.get("_type") in _URL_TYPES and url else dict(entry)
    raise EngineError(ErrorCode.UNSUPPORTED_URL, "Nested collections cannot be downloaded")


def _pick_entry(info: Mapping[str, Any], ctx: DownloadContext) -> Mapping[str, Any] | None:
    entries = list(_raw_entries(info))
    wanted = ctx.entry.media_id if ctx.entry else None
    if wanted:
        for raw in entries:
            if _str(raw.get("id")) == wanted:
                return raw
    return entries[0] if len(entries) == 1 else None


def apply_options(ydl: Any, options: Mapping[str, Any]) -> None:
    """Apply preset options to an existing YoutubeDL, as ``YoutubeDL.__init__`` would:
    the format selector and the post-processors are built at construction time, so
    updating ``params`` alone is not enough."""
    ydl.params.update({key: value for key, value in options.items() if key != "postprocessors"})
    fmt = options.get("format")
    if isinstance(fmt, str):
        ydl.format_selector = ydl.build_format_selector(fmt)
    for definition in options.get("postprocessors", []):
        spec = dict(definition)
        when = spec.pop("when", "post_process")
        processor = get_postprocessor(spec.pop("key"))
        ydl.add_post_processor(processor(ydl, **spec), when=when)


def _lazy_progress_hook(
    ctx: DownloadContext, preset: Preset, info: Mapping[str, Any]
) -> Callable[[dict[str, Any]], None]:
    """``parts`` = formats yt-dlp downloads for this item, read from the first status
    (the final format selection happens inside ``process_ie_result``)."""
    inner: list[Callable[[dict[str, Any]], None]] = []

    def hook(status: dict[str, Any]) -> None:
        if not inner:
            status_info = status.get("info_dict")
            # Step-1 selection used yt-dlp's default format: only valid for video presets.
            fallback = {} if preset in AUDIO_PRESETS else info
            source = status_info if isinstance(status_info, Mapping) else fallback
            requested = source.get("requested_formats")
            parts = len(requested) if isinstance(requested, list) and requested else 1
            inner.append(make_progress_hook(ctx, parts))
        inner[0](status)

    return hook


def _escape_template(path: str) -> str:
    """A literal path inside a yt-dlp output template ("100%" -> "100%%")."""
    return path.replace("%", "%%")


def claim_target(owner: str, target: Path, media_id: str | None) -> Path:
    """Reserve ``target`` (no extension) or ``target (2)``... for job ``owner``, skipping
    names another running job holds.

    When the name carries ``media_id`` (``Title [id]``), only a finished media file
    blocks it: partial files and sidecars there belong to this same media, so a retry
    resumes them (no other job can be writing them: it would hold the claim). Without
    the id, ANY ``<name>.*`` file blocks it, so a different video never resumes or
    consumes another one's partials or sidecars."""
    taken = _has_media if names_media(target, media_id) else has_leftovers
    return claim_path(owner, target, stem=True, taken=taken)


def names_media(target: Path, media_id: str | None) -> bool:
    """``target``'s name contains ``media_id`` as a whole token (as the templates'
    ``[{id}]`` renders it)."""
    if not media_id:
        return False
    token = re.escape(sanitize_component(media_id))
    return re.search(rf"(?<![^\W_]){token}(?![^\W_])", target.name) is not None


def _has_media(stem: Path) -> bool:
    """A finished media file (even a dangling symlink) uses this name."""
    return any(os.path.lexists(_media_file(stem, ext)) for ext in _MEDIA_EXTS)


def _media_file(stem: Path, ext: str) -> Path:
    return stem.with_name(f"{stem.name}.{ext}")


def _snapshot(target: Path) -> frozenset[str]:
    prefix = target.name + "."
    if not target.parent.is_dir():
        return frozenset()
    return frozenset(p.name for p in target.parent.iterdir() if p.name.startswith(prefix))


def _is_partial(name: str) -> bool:
    return name.endswith((".part", ".ytdl")) or ".part-Frag" in name


def cleanup_leftovers(
    target: Path,
    existing: frozenset[str],
    settings: Settings,
    *,
    keep_partials: bool,
    created: frozenset[str],
) -> None:
    """After a failed or canceled download, delete the files THIS job wrote next to
    ``target`` (thumbnails, subtitles, split formats...): the names yt-dlp reported in
    ``created`` and what it derives from them (``.part``, ``.ytdl``, ``-Frag``,
    ``.temp``, ``.orig``), plus ``<target>.<media ext>``: a renaming post-processor
    (ExtractAudio, VideoRemuxer...) reports its output only at the NEXT post-processor's
    hook, and this job holds the claim on the name. Other files are never touched, even
    with a similar name. Partial files are kept on failure when a retry can resume them
    (``keep_partials``), and deleted otherwise."""
    parent, prefix = target.parent, target.name + "."
    if not parent.is_dir():
        return
    reported = {Path(c).name for c in created if Path(c).parent == parent}
    ours = frozenset(reported | {_media_file(target, ext).name for ext in _MEDIA_EXTS})
    for path in parent.iterdir():
        name = path.name
        if not name.startswith(prefix) or not path.is_file() or not _derived(name, ours):
            continue
        partial = _is_partial(name)
        if (partial and not keep_partials) or (not partial and name not in existing):
            try:
                path.unlink()
            except OSError as exc:
                log.warning("Could not remove %s: %s", path, exc)
    prune_empty_dirs(parent, Path(settings.download_dir).expanduser().resolve())


def _derived(name: str, ours: frozenset[str]) -> bool:
    """``name`` is a reported file, or a file yt-dlp makes from one."""
    return any(
        name == own
        or name.startswith((own + ".", own + "-Frag"))
        or name in {_prepended(own, "temp"), _prepended(own, "orig")}
        for own in ours
    )


def _prepended(name: str, tag: str) -> str:
    """yt-dlp post-processors write ``x.temp.mp4`` while rewriting ``x.mp4``, and keep
    the input as ``x.orig.m4a`` when converting to the same extension."""
    base, dot, ext = name.rpartition(".")
    return f"{base}.{tag}.{ext}" if dot else name


def final_path(result: Mapping[str, Any], settings: Settings) -> Path:
    downloads = result.get("requested_downloads") or []
    first = downloads[0] if downloads and isinstance(downloads[0], Mapping) else {}
    raw = _str(first.get("filepath")) or _str(result.get("filepath"))
    if not raw:
        raise EngineError(ErrorCode.UNKNOWN, "yt-dlp did not report the downloaded file")
    path = Path(raw).resolve()
    root = Path(settings.download_dir).expanduser().resolve()
    if not path.is_file():
        raise EngineError(ErrorCode.UNKNOWN, f"Downloaded file not found: {path.name}")
    if not path.is_relative_to(root):
        raise EngineError(ErrorCode.DISK, "yt-dlp wrote outside the download folder")
    return path


# --------------------------------------------------------------------------- metadata


def template_fields(
    info: Mapping[str, Any], platform: Platform, kind: MediaKind, playlist: str | None
) -> dict[str, object]:
    title = _str(info.get("title"))
    if kind is MediaKind.MUSIC:
        title = _str(info.get("track")) or title
    return {
        "title": title,
        "id": _str(info.get("id")),
        "platform": platform,
        "uploader": _uploader(info),
        "artist": _artist(info),
        "album": _str(info.get("album")),
        "album_artist": _album_artist(info),
        "track_number": _int(info.get("track_number")),
        "year": _year(info),
        "playlist": playlist,
    }


def library_item(
    result: Mapping[str, Any],
    path: Path,
    kind: MediaKind,
    preset: Preset,
    platform: Platform,
    source_url: str,
    fields: Mapping[str, object],
    thumbnail_path: str | None,
) -> NewLibraryItem:
    downloads = result.get("requested_downloads") or [{}]
    first: Mapping[str, Any] = downloads[0] if isinstance(downloads[0], Mapping) else {}

    def pick(key: str) -> Any:
        return first.get(key) if first.get(key) is not None else result.get(key)

    is_video = kind is MediaKind.VIDEO
    ext = path.suffix.lower().lstrip(".")
    acodec = _codec(pick("acodec"))
    if preset not in {Preset.VIDEO_BEST, Preset.VIDEO_COMPAT}:
        acodec = _FINAL_ACODEC.get(ext, acodec)
    return NewLibraryItem(
        kind=kind,
        file_path=str(path),
        title=_str(fields.get("title")) or path.stem,
        platform=platform,
        source_url=source_url,
        media_id=_str(result.get("id")),
        artist=_str(fields.get("artist")),
        album=_str(fields.get("album")),
        album_artist=_album_artist(result),
        track_number=_int(result.get("track_number")),
        release_year=_int(fields.get("year")),
        uploader=_str(fields.get("uploader")),
        duration=_float(result.get("duration")),
        width=_int(pick("width")) if is_video else None,
        height=_int(pick("height")) if is_video else None,
        vcodec=_codec(pick("vcodec")) if is_video else None,
        acodec=acodec,
        thumbnail_path=thumbnail_path,
    )


def _is_media_info(info: Mapping[str, Any]) -> bool:
    """True when at least one format is video or audio. yt-dlp's generic extractor (and
    Wikimedia Commons) return PDFs, pictures or archives as single "videos"; those belong
    to the gallery/direct engines. An unknown extension counts as media, except on a
    direct link (yt-dlp calls any unrecognised file there "unknown_video")."""
    direct = bool(info.get("direct"))
    formats = info.get("formats")
    candidates = formats if isinstance(formats, list) and formats else [info]
    for fmt in candidates:
        if not isinstance(fmt, Mapping):
            continue
        ext = str(fmt.get("ext") or "").lower()
        if ext in _MEDIA_EXTS or ((not ext or ext.startswith("unknown")) and not direct):
            return True
        if fmt.get("vcodec") not in (None, "none") or fmt.get("acodec") not in (None, "none"):
            return True
    return False


def _uploader(info: Mapping[str, Any]) -> str | None:
    """Uploader/channel/creator, skipping e-mail addresses (archive.org exposes the
    uploader's e-mail, which must not become a folder name)."""
    for key in ("uploader", "channel", "creator"):
        value = _str(info.get(key))
        if value and not _EMAIL.fullmatch(value):
            return value
    return None


def _artist(info: Mapping[str, Any]) -> str | None:
    artists = info.get("artists")
    if isinstance(artists, list) and artists:
        return ", ".join(str(a) for a in artists if a) or None
    return _str(info.get("artist")) or _str(info.get("creator"))


def _album_artist(info: Mapping[str, Any]) -> str | None:
    artists = info.get("album_artists")
    if isinstance(artists, list) and artists:
        return ", ".join(str(a) for a in artists if a) or None
    return _str(info.get("album_artist"))


def _year(info: Mapping[str, Any]) -> int | None:
    year = _int(info.get("release_year"))
    if year:
        return year
    for key in ("release_date", "upload_date"):
        value = _str(info.get(key))
        if value and len(value) >= 4 and value[:4].isdigit():
            return int(value[:4])
    return None


def _thumbnail_url(info: Mapping[str, Any]) -> str | None:
    url = _str(info.get("thumbnail"))
    if url:
        return url
    thumbs = [t for t in info.get("thumbnails") or [] if isinstance(t, Mapping) and t.get("url")]
    if not thumbs:
        return None
    best = max(thumbs, key=lambda t: (t.get("preference") or 0, t.get("width") or 0))
    return _str(best.get("url"))


def _positive(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool) and value > 0


def _codec(value: object) -> str | None:
    text = _str(value)
    return None if text in {None, "none"} else text


def _str(value: object) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _int(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        return int(value)
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def _float(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value)


# --------------------------------------------------------------------------- thumbnails


def save_thumbnail(url: str | None, thumbs_dir: Path, name: str) -> str | None:
    """Best effort: store a small local copy of ``url`` as ``<thumbs_dir>/<name>.<ext>``.

    Only http(s), only ``image/*``, at most 5 MB, 10 s timeout. Never raises."""
    if not url or not url.startswith(("http://", "https://")):
        return None
    try:
        data, ext = _fetch_image(url)
    except (httpx.HTTPError, OSError, ValueError) as exc:
        log.info("Thumbnail not saved (%s): %s", url, exc)
        return None
    if data is None or ext is None:
        return None
    try:
        thumbs_dir.mkdir(parents=True, exist_ok=True)
        dest = thumbs_dir / f"{sanitize_component(name)}{ext}"
        dest.write_bytes(data)
    except OSError as exc:
        log.warning("Thumbnail not written: %s", exc)
        return None
    return str(dest)


def _fetch_image(url: str) -> tuple[bytes | None, str | None]:
    with (
        httpx.Client(timeout=THUMB_TIMEOUT, follow_redirects=True) as client,
        client.stream("GET", url) as response,
    ):
        if response.status_code != httpx.codes.OK:
            return None, None
        mime = response.headers.get("content-type", "").split(";")[0].strip().lower()
        ext = _IMAGE_TYPES.get(mime)
        declared = _int(response.headers.get("content-length"))
        if ext is None or (declared is not None and declared > THUMB_MAX_BYTES):
            return None, None
        buffer = bytearray()
        for chunk in response.iter_bytes():
            buffer.extend(chunk)
            if len(buffer) > THUMB_MAX_BYTES:
                return None, None
    return bytes(buffer), ext
