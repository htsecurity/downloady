"""Translate a ``Preset`` + ``JobOptions`` + ``Settings`` into yt-dlp options.

Pure: no I/O, no yt-dlp objects. The keys mirror what the yt-dlp CLI produces for the
equivalent flags (checked against ``yt_dlp.parse_options``):

* ``video_best``  ~ ``-f "bv*+ba/b" --merge-output-format mp4/mkv --embed-metadata
  --embed-chapters --embed-thumbnail --convert-thumbnails jpg [--embed-subs] [-S res:H]``
* ``video_compat`` ~ ``-t mp4`` (H.264/AAC preferred, merged/remuxed to MP4, <= 1080p)
* ``audio_best``  ~ ``-x --audio-format best --embed-metadata --embed-thumbnail``
* ``audio_mp3``   ~ ``-x --audio-format mp3 --audio-quality 320K``

Nothing here re-encodes video. Audio is re-encoded only for ``audio_mp3`` (and WAV/AIFF,
which cannot carry a cover, become lossless FLAC under ``audio_best``).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from downloady.models import JobOptions, Preset, Settings

VIDEO_FORMAT = "bv*+ba/b"
AUDIO_FORMAT = "ba/b"
COMPAT_MAX_HEIGHT = 1080
# yt-dlp's "-t mp4" sort order.
COMPAT_FORMAT_SORT: tuple[str, ...] = (
    "vcodec:h264",
    "lang",
    "quality",
    "res",
    "fps",
    "hdr:12",
    "acodec:aac",
)
# Containers yt-dlp may pick when merging: MP4 only when the codecs fit, else MKV.
AUTO_MERGE_FORMAT = "mp4/mkv"
# Single-file downloads (no merge) keep MP4/MOV and common audio containers as they are;
# anything else (WebM, FLV, 3GP...) is remuxed (stream copy) into MKV, which accepts any
# codec and an embedded cover. Without this, EmbedThumbnail fails on e.g. WebM.
AUTO_REMUX_MAPPING = "mp4>mp4/mov>mov/m4a>m4a/mp3>mp3/opus>opus/ogg>ogg/flac>flac/mka>mka/mkv"
# Keep the original audio stream; WAV/AIFF cannot hold a cover -> lossless FLAC.
AUDIO_BEST_CODEC = "wav>flac/aiff>flac/best"
MP3_BITRATE = "320"
THUMBNAIL_FORMAT = "jpg"
SPONSORBLOCK_MARK_CATEGORIES: frozenset[str] = frozenset(
    {
        "sponsor",
        "intro",
        "outro",
        "selfpromo",
        "preview",
        "filler",
        "interaction",
        "music_offtopic",
        "hook",
        "poi_highlight",
        "chapter",
    }
)
SPONSORBLOCK_REMOVE_CATEGORIES: frozenset[str] = frozenset({"sponsor"})
SPONSORBLOCK_CHAPTER_TITLE = "[SponsorBlock]: %(category_names)l"


@dataclass(frozen=True)
class _Choices:
    """Settings after per-job overrides."""

    max_height: int | None
    subtitles: bool
    subtitle_langs: tuple[str, ...]
    sponsorblock: str  # "off" | "mark" | "remove"
    container: str  # "auto" | "mp4" | "mkv"


def _choices(options: JobOptions, settings: Settings, *, is_music: bool) -> _Choices:
    sponsorblock = (
        options.sponsorblock if options.sponsorblock is not None else settings.sponsorblock
    )
    return _Choices(
        max_height=options.max_height if options.max_height is not None else settings.max_height,
        subtitles=options.subtitles if options.subtitles is not None else settings.subtitles,
        subtitle_langs=tuple(settings.subtitle_langs),
        sponsorblock="off" if is_music else sponsorblock,
        container=settings.video_container,
    )


def resolve_music_preset(preset: Preset, settings: Settings, *, is_music: bool) -> Preset:
    """``audio_best`` becomes ``audio_mp3`` for music when ``settings.music_format == "mp3"``."""
    if is_music and preset is Preset.AUDIO_BEST and settings.music_format == "mp3":
        return Preset.AUDIO_MP3
    return preset


def build_ytdlp_options(
    preset: Preset, options: JobOptions, settings: Settings, *, is_music: bool
) -> dict[str, Any]:
    """yt-dlp params for ``preset`` (never ``AUTO``: engines resolve it first).

    ``is_music`` marks a song whose preset follows the user's music defaults: then
    ``settings.music_format`` applies (``"mp3"`` turns ``audio_best`` into MP3 320) and
    SponsorBlock is skipped. ``options`` (per job) override ``settings``.
    """
    if preset is Preset.AUTO:
        raise ValueError("Preset.AUTO must be resolved by the engine before building options")
    choices = _choices(options, settings, is_music=is_music)
    concrete = resolve_music_preset(preset, settings, is_music=is_music)
    if concrete is Preset.VIDEO_BEST:
        return _video_best(choices)
    if concrete is Preset.VIDEO_COMPAT:
        return _video_compat(choices)
    if concrete is Preset.AUDIO_MP3:
        return _audio(choices, codec="mp3", quality=MP3_BITRATE, final_ext="mp3")
    return _audio(choices, codec=AUDIO_BEST_CODEC, quality=None, final_ext=None)


# --------------------------------------------------------------------------- presets


def _video_best(choices: _Choices) -> dict[str, Any]:
    if choices.container == "auto":
        merge, remux = AUTO_MERGE_FORMAT, AUTO_REMUX_MAPPING
    else:
        merge = remux = choices.container
    params: dict[str, Any] = {
        "format": VIDEO_FORMAT,
        "merge_output_format": merge,
        "writethumbnail": True,
        **_subtitle_params(choices),
        "postprocessors": _video_postprocessors(choices, remux=remux),
    }
    if choices.max_height:
        params["format_sort"] = [f"res:{choices.max_height}"]
    return params


def _video_compat(choices: _Choices) -> dict[str, Any]:
    cap = min(choices.max_height or COMPAT_MAX_HEIGHT, COMPAT_MAX_HEIGHT)
    # A hard height filter first (``?`` keeps formats whose height is unknown), then the
    # unrestricted fallback so a source with only bigger formats still downloads.
    fmt = f"bv*[height<=?{cap}]+ba/b[height<=?{cap}]/{VIDEO_FORMAT}"
    return {
        "format": fmt,
        "format_sort": list(COMPAT_FORMAT_SORT),
        "merge_output_format": "mp4",
        "final_ext": "mp4",
        "writethumbnail": True,
        **_subtitle_params(choices),
        "postprocessors": _video_postprocessors(choices, remux="mp4"),
    }


def _audio(
    choices: _Choices, *, codec: str, quality: str | None, final_ext: str | None
) -> dict[str, Any]:
    extract: dict[str, Any] = {"key": "FFmpegExtractAudio", "preferredcodec": codec}
    if quality is not None:
        extract["preferredquality"] = quality
    postprocessors = [
        *_sponsorblock_pre(choices),
        _thumbnail_convertor(),
        extract,
        *_sponsorblock_post(choices),
        _metadata(),
        _embed_thumbnail(),
    ]
    params: dict[str, Any] = {
        "format": AUDIO_FORMAT,
        "writethumbnail": True,
        "postprocessors": postprocessors,
    }
    if final_ext:
        params["final_ext"] = final_ext
    return params


# --------------------------------------------------------------------------- pieces


def _video_postprocessors(choices: _Choices, *, remux: str) -> list[dict[str, Any]]:
    """Same order as ``yt_dlp.__init__.get_postprocessors``."""
    subtitles = [{"key": "FFmpegEmbedSubtitle", "already_have_subtitle": False}]
    return [
        *_sponsorblock_pre(choices),
        _thumbnail_convertor(),
        {"key": "FFmpegVideoRemuxer", "preferedformat": remux},
        *(subtitles if choices.subtitles else []),
        *_sponsorblock_post(choices),
        _metadata(),
        _embed_thumbnail(),
    ]


def _subtitle_params(choices: _Choices) -> dict[str, Any]:
    if not choices.subtitles or not choices.subtitle_langs:
        return {}
    # "es" also matches regional variants such as "es-419"; "pt-BR" stays exact.
    langs = [lang if "-" in lang else f"{lang}(-.+)?" for lang in choices.subtitle_langs]
    return {"writesubtitles": True, "subtitleslangs": langs}


def _sponsorblock_pre(choices: _Choices) -> list[dict[str, Any]]:
    if choices.sponsorblock == "mark":
        categories = set(SPONSORBLOCK_MARK_CATEGORIES)
    elif choices.sponsorblock == "remove":
        categories = set(SPONSORBLOCK_REMOVE_CATEGORIES)
    else:
        return []
    return [{"key": "SponsorBlock", "categories": categories, "when": "after_filter"}]


def _sponsorblock_post(choices: _Choices) -> list[dict[str, Any]]:
    if choices.sponsorblock not in {"mark", "remove"}:
        return []
    remove = set(SPONSORBLOCK_REMOVE_CATEGORIES) if choices.sponsorblock == "remove" else set()
    return [
        {
            "key": "ModifyChapters",
            "remove_sponsor_segments": remove,
            "sponsorblock_chapter_title": SPONSORBLOCK_CHAPTER_TITLE,
        }
    ]


def _thumbnail_convertor() -> dict[str, Any]:
    return {"key": "FFmpegThumbnailsConvertor", "format": THUMBNAIL_FORMAT, "when": "before_dl"}


def _metadata() -> dict[str, Any]:
    return {"key": "FFmpegMetadata", "add_metadata": True, "add_chapters": True}


def _embed_thumbnail() -> dict[str, Any]:
    return {"key": "EmbedThumbnail", "already_have_thumbnail": False}
