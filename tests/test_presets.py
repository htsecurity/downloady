from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest
import yt_dlp

from downloady.engines.presets import (
    AUDIO_BEST_CODEC,
    AUTO_REMUX_MAPPING,
    COMPAT_FORMAT_SORT,
    SPONSORBLOCK_MARK_CATEGORIES,
    build_ytdlp_options,
    resolve_music_preset,
)
from downloady.models import JobOptions, Preset, Settings


def _settings(tmp_path: Path, **overrides: Any) -> Settings:
    return Settings(download_dir=str(tmp_path), **overrides)


def _pp(options: dict[str, Any], key: str) -> dict[str, Any] | None:
    return next((pp for pp in options["postprocessors"] if pp["key"] == key), None)


def _keys(options: dict[str, Any]) -> list[str]:
    return [pp["key"] for pp in options["postprocessors"]]


# --------------------------------------------------------------------------- pure cases


def test_auto_preset_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="AUTO"):
        build_ytdlp_options(Preset.AUTO, JobOptions(), _settings(tmp_path), is_music=False)


def test_video_best_defaults_merge_original_streams_without_reencoding(tmp_path: Path) -> None:
    # Act
    opts = build_ytdlp_options(Preset.VIDEO_BEST, JobOptions(), _settings(tmp_path), is_music=False)

    # Assert
    assert opts["format"] == "bv*+ba/b"
    assert opts["merge_output_format"] == "mp4/mkv"
    assert "format_sort" not in opts
    assert opts["writethumbnail"] is True
    assert "writesubtitles" not in opts
    assert _keys(opts) == [
        "FFmpegThumbnailsConvertor",
        "FFmpegVideoRemuxer",
        "FFmpegMetadata",
        "EmbedThumbnail",
    ]
    assert _pp(opts, "FFmpegVideoRemuxer") == {
        "key": "FFmpegVideoRemuxer",
        "preferedformat": AUTO_REMUX_MAPPING,
    }
    assert _pp(opts, "FFmpegMetadata") == {
        "key": "FFmpegMetadata",
        "add_metadata": True,
        "add_chapters": True,
    }
    assert _pp(opts, "FFmpegThumbnailsConvertor") == {
        "key": "FFmpegThumbnailsConvertor",
        "format": "jpg",
        "when": "before_dl",
    }
    assert not {"FFmpegVideoConvertor", "FFmpegExtractAudio"} & set(_keys(opts))


@pytest.mark.parametrize("container", ["mp4", "mkv"])
def test_video_best_forced_container_merges_and_remuxes_into_it(
    tmp_path: Path, container: str
) -> None:
    settings = _settings(tmp_path, video_container=container)

    opts = build_ytdlp_options(Preset.VIDEO_BEST, JobOptions(), settings, is_music=False)

    assert opts["merge_output_format"] == container
    assert _pp(opts, "FFmpegVideoRemuxer") == {
        "key": "FFmpegVideoRemuxer",
        "preferedformat": container,
    }


def test_video_best_max_height_from_settings_uses_format_sort(tmp_path: Path) -> None:
    opts = build_ytdlp_options(
        Preset.VIDEO_BEST, JobOptions(), _settings(tmp_path, max_height=720), is_music=False
    )
    assert opts["format_sort"] == ["res:720"]


def test_job_options_override_settings(tmp_path: Path) -> None:
    # Arrange
    settings = _settings(tmp_path, max_height=2160, subtitles=False, sponsorblock="off")
    options = JobOptions(max_height=480, subtitles=True, sponsorblock="remove")

    # Act
    opts = build_ytdlp_options(Preset.VIDEO_BEST, options, settings, is_music=False)

    # Assert
    assert opts["format_sort"] == ["res:480"]
    assert opts["writesubtitles"] is True
    assert _pp(opts, "SponsorBlock") is not None


def test_job_options_can_turn_settings_off(tmp_path: Path) -> None:
    settings = _settings(tmp_path, subtitles=True, sponsorblock="mark")
    options = JobOptions(subtitles=False, sponsorblock="off")

    opts = build_ytdlp_options(Preset.VIDEO_BEST, options, settings, is_music=False)

    assert "writesubtitles" not in opts
    assert "SponsorBlock" not in _keys(opts)
    assert "ModifyChapters" not in _keys(opts)


def test_subtitles_are_downloaded_and_embedded_with_regional_variants(tmp_path: Path) -> None:
    settings = _settings(tmp_path, subtitles=True, subtitle_langs=["es", "pt-BR"])

    opts = build_ytdlp_options(Preset.VIDEO_BEST, JobOptions(), settings, is_music=False)

    assert opts["writesubtitles"] is True
    assert opts["subtitleslangs"] == ["es(-.+)?", "pt-BR"]
    assert _pp(opts, "FFmpegEmbedSubtitle") == {
        "key": "FFmpegEmbedSubtitle",
        "already_have_subtitle": False,
    }
    # Subtitles must be embedded before ModifyChapters/metadata, like the yt-dlp CLI.
    assert _keys(opts).index("FFmpegEmbedSubtitle") < _keys(opts).index("FFmpegMetadata")


def test_subtitles_enabled_without_languages_adds_nothing(tmp_path: Path) -> None:
    settings = _settings(tmp_path, subtitles=True, subtitle_langs=[])

    opts = build_ytdlp_options(Preset.VIDEO_BEST, JobOptions(), settings, is_music=False)

    assert "writesubtitles" not in opts


def test_sponsorblock_mark_adds_chapters_without_removing(tmp_path: Path) -> None:
    settings = _settings(tmp_path, sponsorblock="mark")

    opts = build_ytdlp_options(Preset.VIDEO_BEST, JobOptions(), settings, is_music=False)

    sponsor = _pp(opts, "SponsorBlock")
    chapters = _pp(opts, "ModifyChapters")
    assert sponsor is not None and chapters is not None
    assert sponsor["categories"] == set(SPONSORBLOCK_MARK_CATEGORIES)
    assert sponsor["when"] == "after_filter"
    assert chapters["remove_sponsor_segments"] == set()
    assert _keys(opts).index("ModifyChapters") < _keys(opts).index("FFmpegMetadata")


def test_sponsorblock_remove_cuts_sponsor_segments(tmp_path: Path) -> None:
    settings = _settings(tmp_path, sponsorblock="remove")

    opts = build_ytdlp_options(Preset.VIDEO_BEST, JobOptions(), settings, is_music=False)

    sponsor = _pp(opts, "SponsorBlock")
    chapters = _pp(opts, "ModifyChapters")
    assert sponsor is not None and chapters is not None
    assert sponsor["categories"] == {"sponsor"}
    assert chapters["remove_sponsor_segments"] == {"sponsor"}


def test_video_compat_mirrors_the_ytdlp_mp4_alias(tmp_path: Path) -> None:
    opts = build_ytdlp_options(
        Preset.VIDEO_COMPAT, JobOptions(), _settings(tmp_path), is_music=False
    )

    assert opts["format_sort"] == list(COMPAT_FORMAT_SORT)
    assert opts["format"] == "bv*[height<=?1080]+ba/b[height<=?1080]/bv*+ba/b"
    assert opts["merge_output_format"] == "mp4"
    assert opts["final_ext"] == "mp4"
    assert _pp(opts, "FFmpegVideoRemuxer") == {
        "key": "FFmpegVideoRemuxer",
        "preferedformat": "mp4",
    }
    assert "FFmpegVideoConvertor" not in _keys(opts)


@pytest.mark.parametrize(("max_height", "cap"), [(None, 1080), (720, 720), (2160, 1080)])
def test_video_compat_caps_at_1080_unless_smaller(
    tmp_path: Path, max_height: int | None, cap: int
) -> None:
    opts = build_ytdlp_options(
        Preset.VIDEO_COMPAT, JobOptions(max_height=max_height), _settings(tmp_path), is_music=False
    )
    assert opts["format"].startswith(f"bv*[height<=?{cap}]+ba/b[height<=?{cap}]")


def test_audio_best_keeps_the_original_stream(tmp_path: Path) -> None:
    opts = build_ytdlp_options(Preset.AUDIO_BEST, JobOptions(), _settings(tmp_path), is_music=False)

    assert opts["format"] == "ba/b"
    assert "final_ext" not in opts
    assert _pp(opts, "FFmpegExtractAudio") == {
        "key": "FFmpegExtractAudio",
        "preferredcodec": AUDIO_BEST_CODEC,
    }
    assert _keys(opts)[-2:] == ["FFmpegMetadata", "EmbedThumbnail"]
    assert "writesubtitles" not in opts
    assert "merge_output_format" not in opts


def test_audio_mp3_is_320_kbps(tmp_path: Path) -> None:
    opts = build_ytdlp_options(Preset.AUDIO_MP3, JobOptions(), _settings(tmp_path), is_music=False)

    assert opts["final_ext"] == "mp3"
    assert _pp(opts, "FFmpegExtractAudio") == {
        "key": "FFmpegExtractAudio",
        "preferredcodec": "mp3",
        "preferredquality": "320",
    }


def test_music_format_mp3_turns_audio_best_into_mp3_for_music(tmp_path: Path) -> None:
    settings = _settings(tmp_path, music_format="mp3")

    opts = build_ytdlp_options(Preset.AUDIO_BEST, JobOptions(), settings, is_music=True)

    extract = _pp(opts, "FFmpegExtractAudio")
    assert extract is not None and extract["preferredcodec"] == "mp3"


def test_music_format_original_keeps_audio_best_for_music(tmp_path: Path) -> None:
    settings = _settings(tmp_path, music_format="original")

    opts = build_ytdlp_options(Preset.AUDIO_BEST, JobOptions(), settings, is_music=True)

    extract = _pp(opts, "FFmpegExtractAudio")
    assert extract is not None and extract["preferredcodec"] == AUDIO_BEST_CODEC


def test_music_format_is_ignored_when_not_music(tmp_path: Path) -> None:
    settings = _settings(tmp_path, music_format="mp3")
    assert resolve_music_preset(Preset.AUDIO_BEST, settings, is_music=False) is Preset.AUDIO_BEST
    assert resolve_music_preset(Preset.VIDEO_BEST, settings, is_music=True) is Preset.VIDEO_BEST


def test_music_skips_sponsorblock(tmp_path: Path) -> None:
    settings = _settings(tmp_path, sponsorblock="remove")

    opts = build_ytdlp_options(Preset.AUDIO_BEST, JobOptions(), settings, is_music=True)

    assert "SponsorBlock" not in _keys(opts)


def test_non_music_audio_keeps_sponsorblock(tmp_path: Path) -> None:
    settings = _settings(tmp_path, sponsorblock="remove")

    opts = build_ytdlp_options(Preset.AUDIO_BEST, JobOptions(), settings, is_music=False)

    assert _keys(opts)[0] == "SponsorBlock"
    assert "ModifyChapters" in _keys(opts)


def test_builder_returns_fresh_objects(tmp_path: Path) -> None:
    settings = _settings(tmp_path, sponsorblock="mark")
    first = build_ytdlp_options(Preset.VIDEO_BEST, JobOptions(), settings, is_music=False)
    first["postprocessors"][0]["categories"].clear()

    second = build_ytdlp_options(Preset.VIDEO_BEST, JobOptions(), settings, is_music=False)

    assert second["postprocessors"][0]["categories"] == set(SPONSORBLOCK_MARK_CATEGORIES)


# --------------------------------------------------------------------------- real yt-dlp


ALL_PRESETS = [Preset.VIDEO_BEST, Preset.VIDEO_COMPAT, Preset.AUDIO_BEST, Preset.AUDIO_MP3]


@pytest.mark.parametrize("preset", ALL_PRESETS)
@pytest.mark.parametrize("sponsorblock", ["off", "mark", "remove"])
def test_options_are_accepted_by_ytdlp(tmp_path: Path, preset: Preset, sponsorblock: str) -> None:
    """yt-dlp builds every format selector and post-processor from our options."""
    settings = _settings(tmp_path, subtitles=True, sponsorblock=sponsorblock, max_height=720)
    opts = build_ytdlp_options(preset, JobOptions(), settings, is_music=False)

    with yt_dlp.YoutubeDL({"quiet": True, **opts}) as ydl:
        processors = [type(pp).__name__ for pps in ydl._pps.values() for pp in pps]

    assert len(processors) == len(opts["postprocessors"])


def test_option_values_match_the_ytdlp_cli(tmp_path: Path) -> None:
    """Our mapping matches what yt-dlp's own CLI parser produces for the same flags."""
    cli = yt_dlp.parse_options(["-t", "mp4"]).ydl_opts
    ours = build_ytdlp_options(
        Preset.VIDEO_COMPAT, JobOptions(), _settings(tmp_path), is_music=False
    )
    assert ours["format_sort"] == cli["format_sort"]
    assert ours["merge_output_format"] == cli["merge_output_format"]
    assert ours["final_ext"] == cli["final_ext"]
    remux = next(pp for pp in cli["postprocessors"] if pp["key"] == "FFmpegVideoRemuxer")
    assert _pp(ours, "FFmpegVideoRemuxer") == remux


def _formats() -> list[dict[str, Any]]:
    """Synthetic YouTube-like format list (made-up URLs)."""
    video = [
        ("av01-2160", "av01.0.12M.08", "mp4", 2160, 9),
        ("vp9-1440", "vp9", "webm", 1440, 8),
        ("avc-1080", "avc1.640028", "mp4", 1080, 7),
        ("vp9-1080", "vp9", "webm", 1080, 7),
        ("avc-720", "avc1.4d401f", "mp4", 720, 6),
        ("vp9-720", "vp9", "webm", 720, 6),
        ("avc-360", "avc1.4d401e", "mp4", 360, 4),
    ]
    formats: list[dict[str, Any]] = [
        {
            "format_id": fid,
            "url": f"https://media.invalid/{fid}",
            "ext": ext,
            "vcodec": vcodec,
            "acodec": "none",
            "height": height,
            "width": height * 16 // 9,
            "quality": quality,
            "tbr": height * 2,
        }
        for fid, vcodec, ext, height, quality in video
    ]
    formats += [
        {
            "format_id": "a-aac",
            "url": "https://media.invalid/a-aac",
            "ext": "m4a",
            "vcodec": "none",
            "acodec": "mp4a.40.2",
            "abr": 128,
            "quality": 3,
        },
        {
            "format_id": "a-opus",
            "url": "https://media.invalid/a-opus",
            "ext": "webm",
            "vcodec": "none",
            "acodec": "opus",
            "abr": 160,
            "quality": 3,
        },
    ]
    return formats


def _select(opts: dict[str, Any]) -> list[str]:
    info = {
        "id": "x1",
        "title": "Synthetic",
        "extractor": "fake",
        "extractor_key": "Fake",
        "webpage_url": "https://example.invalid/x1",
        "formats": copy.deepcopy(_formats()),
    }
    params = {k: v for k, v in opts.items() if k != "postprocessors"}
    with yt_dlp.YoutubeDL({"quiet": True, **params}) as ydl:
        result = ydl.process_ie_result(info, download=False)
    requested = result.get("requested_formats") or [result]
    return [str(fmt["format_id"]) for fmt in requested]


def test_ytdlp_selects_best_video_and_audio_for_video_best(tmp_path: Path) -> None:
    opts = build_ytdlp_options(Preset.VIDEO_BEST, JobOptions(), _settings(tmp_path), is_music=False)
    assert _select(opts) == ["av01-2160", "a-opus"]


def test_ytdlp_respects_max_height_for_video_best(tmp_path: Path) -> None:
    opts = build_ytdlp_options(
        Preset.VIDEO_BEST, JobOptions(max_height=1080), _settings(tmp_path), is_music=False
    )
    selected = _select(opts)
    assert selected[0] in {"avc-1080", "vp9-1080"}


def test_ytdlp_selects_h264_aac_at_most_1080p_for_compat(tmp_path: Path) -> None:
    opts = build_ytdlp_options(
        Preset.VIDEO_COMPAT, JobOptions(), _settings(tmp_path), is_music=False
    )
    assert _select(opts) == ["avc-1080", "a-aac"]


def test_ytdlp_compat_cap_beats_quality_order(tmp_path: Path) -> None:
    opts = build_ytdlp_options(
        Preset.VIDEO_COMPAT, JobOptions(max_height=720), _settings(tmp_path), is_music=False
    )
    assert _select(opts) == ["avc-720", "a-aac"]


@pytest.mark.parametrize("preset", [Preset.AUDIO_BEST, Preset.AUDIO_MP3])
def test_ytdlp_selects_best_audio_for_audio_presets(tmp_path: Path, preset: Preset) -> None:
    opts = build_ytdlp_options(preset, JobOptions(), _settings(tmp_path), is_music=False)
    assert _select(opts) == ["a-opus"]
