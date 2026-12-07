"""YtDlpEngine tests.

* Unit tests drive the engine through a fake ``YoutubeDL`` fed SYNTHETIC info dicts
  (made-up titles/ids shaped like real yt-dlp output).
* Local integration tests use the REAL ``YoutubeDL`` (format selection, downloads,
  merging, post-processors) on media generated with ffmpeg and served from 127.0.0.1.
* ``network`` tests hit archive.org (CC0 item) and YouTube (Blender open movie).
"""

from __future__ import annotations

import copy
import functools
import http.server
import json
import shutil
import subprocess
import threading
from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx
import yt_dlp
from yt_dlp.utils import DownloadError

from downloady.engines.base import DownloadContext, EngineError, JobCancelledError, ProgressUpdate
from downloady.engines.ytdlp import (
    MAX_ENTRIES,
    TRUNCATED_WARNING,
    YtDlpEngine,
    available_heights,
    claim_target,
    collection_type,
    plan_download,
    save_thumbnail,
)
from downloady.models import (
    EntryMeta,
    ErrorCode,
    JobOptions,
    JobPhase,
    MediaKind,
    Preset,
    Settings,
)

YT = "https://www.youtube.com/watch?v=synthetic01"
THUMB = "https://img.invalid/thumb.jpg"


# --------------------------------------------------------------------------- synthetic data


def _video_formats() -> list[dict[str, Any]]:
    return [
        {"format_id": "v1", "ext": "mp4", "vcodec": "avc1", "acodec": "none", "height": 1080},
        {"format_id": "v2", "ext": "webm", "vcodec": "vp9", "acodec": "none", "height": 720},
        {"format_id": "v3", "ext": "mp4", "vcodec": "avc1", "acodec": "none", "height": 720},
        {"format_id": "v4", "ext": "mp4", "vcodec": "avc1", "acodec": "mp4a", "height": 360},
        {"format_id": "a1", "ext": "m4a", "vcodec": "none", "acodec": "mp4a.40.2"},
    ]


def video_info(**overrides: Any) -> dict[str, Any]:
    info: dict[str, Any] = {
        "_type": "video",
        "id": "synthetic01",
        "title": "Synthetic 100% Clip",
        "uploader": "Test Channel",
        "extractor_key": "Youtube",
        "duration": 61,
        "upload_date": "20240102",
        "thumbnail": THUMB,
        "webpage_url": YT,
        "formats": _video_formats(),
        "requested_formats": [{"format_id": "v1"}, {"format_id": "a1"}],
    }
    info.update(overrides)
    return info


def song_info() -> dict[str, Any]:
    return video_info(
        id="synthsong01",
        title="Imaginary Band - Made Up Song (Official Audio)",
        track="Made Up Song",
        artists=["Imaginary Band"],
        album="Nowhere Album",
        track_number=3,
        release_year=2021,
        uploader="Imaginary Band - Topic",
    )


def audio_only_info() -> dict[str, Any]:
    """archive.org-like: codecs unknown, extension tells it is audio."""
    return {
        "id": "synthetic-item/track01.mp3",
        "title": "Synthetic Track",
        "extractor_key": "ArchiveOrg",
        "duration": 12.5,
        "formats": [
            {"format_id": "0", "ext": "ogg", "vcodec": None, "acodec": None, "height": 0},
            {"format_id": "1", "ext": "mp3", "vcodec": None, "acodec": "mp3", "height": 0},
        ],
    }


def _stub(n: int, ie_key: str = "Youtube") -> dict[str, Any]:
    return {
        "_type": "url",
        "ie_key": ie_key,
        "id": f"vid{n:08d}",
        "url": f"https://www.youtube.com/watch?v=vid{n:08d}",
        "title": f"Synthetic Video {n}",
        "channel": "Test Channel",
        "duration": 30 + n,
        "thumbnails": [{"url": f"https://img.invalid/{n}.jpg", "width": 120}],
    }


def playlist_info(count: int = 3, **overrides: Any) -> dict[str, Any]:
    info: dict[str, Any] = {
        "_type": "playlist",
        "id": "PLsynthetic",
        "title": "Synthetic Playlist",
        "uploader": "Test Channel",
        "extractor_key": "YoutubeTab",
        "webpage_url": "https://www.youtube.com/playlist?list=PLsynthetic",
        "entries": [_stub(i) for i in range(count)],
    }
    info.update(overrides)
    return info


# --------------------------------------------------------------------------- fake YoutubeDL


class FakeYDL:
    """Stands in for ``yt_dlp.YoutubeDL``; ``process_ie_result`` writes a small file."""

    def __init__(self, params: dict[str, Any], world: World) -> None:
        self.params: dict[str, Any] = {
            **params,
            "outtmpl": {"default": "%(title)s [%(id)s].%(ext)s"},
        }
        self.world = world
        self.processors: list[str] = []
        self.progress_hooks: list[Callable[[dict[str, Any]], None]] = []
        self.format_spec: str | None = None
        world.instances.append(self)

    def __enter__(self) -> FakeYDL:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def extract_info(self, url: str, download: bool = True) -> Any:
        assert download is False
        self.world.extracted.append(url)
        value = self.world.infos.get(url)
        if isinstance(value, BaseException):
            raise value
        return copy.deepcopy(value)

    def build_format_selector(self, spec: str) -> str:
        self.format_spec = spec
        return spec

    def add_post_processor(self, pp: object, when: str = "post_process") -> None:
        self.processors.append(f"{type(pp).__name__}@{when}")

    def add_progress_hook(self, hook: Callable[[dict[str, Any]], None]) -> None:
        self.progress_hooks.append(hook)

    @staticmethod
    def sanitize_info(info: dict[str, Any], remove_private_keys: bool = False) -> dict[str, Any]:
        assert remove_private_keys is True
        drop = {"requested_formats", "requested_downloads", "filepath"}
        return {k: v for k, v in info.items() if k not in drop}

    def process_ie_result(self, info: dict[str, Any], download: bool = True) -> dict[str, Any]:
        assert download is True
        assert "requested_formats" not in info  # sanitize_info ran first
        template = self.params["outtmpl"]["default"]
        stem = template.removesuffix(".%(ext)s").replace("%%", "%")
        path = Path(f"{stem}.{self.world.ext}")
        path.parent.mkdir(parents=True, exist_ok=True)
        side = [f"{stem}.{extra}" for extra in self.world.side_files]
        for name in side:
            Path(name).write_bytes(b"x")
        self._report_files(side)
        if self.world.during is not None:
            self.world.during(Path(stem))
        fmt = f"{stem}.f1.{self.world.ext}"
        for status in self.world.statuses:
            for hook in self.progress_hooks:
                hook({**status, "filename": fmt, "tmpfilename": f"{fmt}.part"})
        if self.world.fail_with is not None:
            raise self.world.fail_with
        path.write_bytes(b"media")
        download_info = {"filepath": str(path), **self.world.download_fields}
        return {**info, "requested_downloads": [download_info]}

    def _report_files(self, names: list[str]) -> None:
        """Side files (thumbnails, subtitles, parts) reach the engine like yt-dlp's
        post-processor hooks report them."""
        if not names:
            return
        status = {
            "status": "started",
            "postprocessor": "FakeFiles",
            "info_dict": {"__files_to_move": dict.fromkeys(names)},
        }
        for hook in self.params.get("postprocessor_hooks", []):
            hook(dict(status))


class World:
    """Everything the fake sees and records."""

    def __init__(self, infos: dict[str, Any]) -> None:
        self.infos = infos
        self.extracted: list[str] = []
        self.instances: list[FakeYDL] = []
        self.ext = "mp4"
        self.side_files: list[str] = []
        self.statuses: list[dict[str, Any]] = []
        self.fail_with: BaseException | None = None
        self.during: Callable[[Path], None] | None = None  # runs mid-download with the stem
        self.download_fields: dict[str, Any] = {
            "width": 1920,
            "height": 1080,
            "vcodec": "avc1.640028",
            "acodec": "mp4a.40.2",
        }
        self.thumb_calls: list[tuple[str | None, Path, str]] = []

    def engine(self) -> YtDlpEngine:
        def saver(url: str | None, folder: Path, name: str) -> str | None:
            self.thumb_calls.append((url, folder, name))
            return str(folder / f"{name}.jpg")

        return YtDlpEngine(ydl_factory=lambda params: FakeYDL(params, self), thumbnail_saver=saver)

    @property
    def ydl(self) -> FakeYDL:
        return self.instances[-1]


def _settings(tmp_path: Path, **overrides: Any) -> Settings:
    return Settings(download_dir=str(tmp_path / "lib"), **overrides)


def _ctx(
    tmp_path: Path,
    url: str = YT,
    preset: Preset = Preset.AUTO,
    *,
    settings: Settings | None = None,
    updates: list[ProgressUpdate] | None = None,
    entry: EntryMeta | None = None,
    options: JobOptions | None = None,
    cancel_event: threading.Event | None = None,
) -> DownloadContext:
    sink: list[ProgressUpdate] = updates if updates is not None else []
    return DownloadContext(
        job_id="job-1",
        url=url,
        preset=preset,
        options=options or JobOptions(),
        settings=settings or _settings(tmp_path),
        thumbs_dir=tmp_path / "thumbs",
        report=sink.append,
        cancel_event=cancel_event or threading.Event(),
        entry=entry,
    )


# --------------------------------------------------------------------------- inspect


def test_inspect_single_video(tmp_path: Path) -> None:
    world = World({YT: video_info()})

    result = world.engine().inspect(YT, _settings(tmp_path))

    assert result.engine == "ytdlp"
    assert result.platform == "youtube"
    assert result.platform_name == "YouTube"
    assert result.kind is MediaKind.VIDEO
    assert result.suggested_preset is Preset.VIDEO_BEST
    assert result.is_collection is False
    assert result.media_id == "synthetic01"
    assert result.title == "Synthetic 100% Clip"
    assert result.uploader == "Test Channel"
    assert result.thumbnail == THUMB
    assert result.duration == 61.0
    assert result.available_heights == [1080, 720, 360]
    assert result.is_live is False
    params = world.ydl.params
    assert params["extract_flat"] == "in_playlist"
    assert params["playlistend"] == MAX_ENTRIES + 1
    assert params["noplaylist"] is True


def test_inspect_live_stream_is_flagged(tmp_path: Path) -> None:
    world = World({YT: video_info(live_status="is_live", is_live=True)})

    result = world.engine().inspect(YT, _settings(tmp_path))

    assert result.is_live is True


def test_inspect_audio_only_source_suggests_audio(tmp_path: Path) -> None:
    url = "https://archive.org/details/synthetic-item/track01.mp3"
    world = World({url: audio_only_info()})

    result = world.engine().inspect(url, _settings(tmp_path))

    assert result.platform == "archive"
    assert result.kind is MediaKind.AUDIO
    assert result.suggested_preset is Preset.AUDIO_BEST
    assert result.available_heights == []


def test_inspect_youtube_music_metadata_suggests_music(tmp_path: Path) -> None:
    world = World({YT: song_info()})

    result = world.engine().inspect(YT, _settings(tmp_path))

    assert result.kind is MediaKind.MUSIC
    assert result.suggested_preset is Preset.AUDIO_BEST


def test_track_metadata_outside_youtube_is_not_music(tmp_path: Path) -> None:
    url = "https://archive.org/details/synthetic-item/track01.mp3"
    info = {**audio_only_info(), "track": "Synthetic Track", "artist": "Nobody"}
    world = World({url: info})

    result = world.engine().inspect(url, _settings(tmp_path))

    assert result.kind is MediaKind.AUDIO


def test_inspect_audio_first_platform_suggests_music(tmp_path: Path) -> None:
    url = "https://soundcloud.com/synthetic-artist/synthetic-track"
    world = World({url: video_info(extractor_key="Soundcloud", formats=[])})

    result = world.engine().inspect(url, _settings(tmp_path))

    assert result.platform == "soundcloud"
    assert result.kind is MediaKind.MUSIC
    assert result.suggested_preset is Preset.AUDIO_BEST


def test_inspect_unknown_site_uses_extractor_key_as_platform(tmp_path: Path) -> None:
    url = "https://videos.example.org/w/abc"
    world = World({url: video_info(extractor_key="PeerTube")})

    result = world.engine().inspect(url, _settings(tmp_path))

    assert result.platform == "peertube"
    assert result.platform_name == "videos.example.org"


def test_inspect_playlist_lists_entries(tmp_path: Path) -> None:
    url = "https://www.youtube.com/playlist?list=PLsynthetic"
    world = World({url: playlist_info(3)})

    result = world.engine().inspect(url, _settings(tmp_path))

    assert result.is_collection is True
    assert result.collection_type == "playlist"
    assert result.entry_count == 3
    assert result.kind is MediaKind.VIDEO
    assert result.truncated is False
    assert result.warnings == []
    first = result.entries[0]
    assert first.url == "https://www.youtube.com/watch?v=vid00000000"
    assert first.media_id == "vid00000000"
    assert first.title == "Synthetic Video 0"
    assert first.artist == "Test Channel"
    assert first.duration == 30.0
    assert first.thumbnail == "https://img.invalid/0.jpg"


def test_inspect_skips_unusable_entries(tmp_path: Path) -> None:
    url = "https://www.youtube.com/playlist?list=PLsynthetic"
    info = playlist_info(2)
    info["entries"] += [None, {"_type": "url", "url": "not-a-url", "id": "x"}]
    world = World({url: info})

    result = world.engine().inspect(url, _settings(tmp_path))

    assert [e.media_id for e in result.entries] == ["vid00000000", "vid00000001"]


def test_inspect_caps_huge_playlists(tmp_path: Path) -> None:
    url = "https://www.youtube.com/playlist?list=PLsynthetic"
    world = World({url: playlist_info(MAX_ENTRIES + 1)})

    result = world.engine().inspect(url, _settings(tmp_path))

    assert result.entry_count == MAX_ENTRIES
    assert len(result.entries) == MAX_ENTRIES
    assert result.truncated is True
    assert result.warnings == [TRUNCATED_WARNING]


def test_inspect_reports_truncation_from_playlist_count(tmp_path: Path) -> None:
    url = "https://www.youtube.com/playlist?list=PLsynthetic"
    world = World({url: playlist_info(5, playlist_count=MAX_ENTRIES + 50)})

    result = world.engine().inspect(url, _settings(tmp_path))

    assert result.truncated is True
    assert result.entry_count == 5


def test_inspect_channel_expands_tabs_one_level(tmp_path: Path) -> None:
    # Arrange: a channel URL that yields its tabs; the shorts tab is broken.
    channel = "https://www.youtube.com/@synthetic"
    videos, shorts, broken = (f"{channel}/videos", f"{channel}/shorts", f"{channel}/streams")
    tabs = [
        {"_type": "url", "ie_key": "YoutubeTab", "url": videos, "title": "Videos"},
        {"_type": "url", "ie_key": "YoutubeTab", "url": shorts, "title": "Shorts"},
        {"_type": "url", "ie_key": "YoutubeTab", "url": broken, "title": "Live"},
    ]
    world = World(
        {
            channel: playlist_info(0, entries=tabs, id="UCsynthetic", channel_id="UCsynthetic"),
            videos: playlist_info(2),
            shorts: playlist_info(0, entries=[_stub(10)]),
            broken: DownloadError("ERROR: [youtube:tab] This channel does not have a streams tab"),
        }
    )

    # Act
    result = world.engine().inspect(channel, _settings(tmp_path))

    # Assert
    assert result.collection_type == "channel"
    assert [e.media_id for e in result.entries] == ["vid00000000", "vid00000001", "vid00000010"]
    assert world.extracted == [channel, videos, shorts, broken]


def test_inspect_inline_playlist_entries_are_expanded(tmp_path: Path) -> None:
    url = "https://www.youtube.com/playlist?list=PLsynthetic"
    inner = playlist_info(2, webpage_url="https://www.youtube.com/playlist?list=PLinner")
    world = World({url: playlist_info(0, entries=[inner])})

    result = world.engine().inspect(url, _settings(tmp_path))

    assert result.entry_count == 2
    assert result.collection_type == "channel"


def test_inspect_inline_full_entries_point_at_the_collection(tmp_path: Path) -> None:
    """archive.org reports the item page as every file's webpage_url."""
    url = "https://archive.org/details/synthetic-item"
    entries = [
        {**audio_only_info(), "id": f"synthetic-item/t{i}.mp3", "webpage_url": url}
        for i in range(2)
    ]
    world = World(
        {url: playlist_info(0, entries=entries, webpage_url=url, extractor_key="ArchiveOrg")}
    )

    result = world.engine().inspect(url, _settings(tmp_path))

    assert [e.url for e in result.entries] == [url, url]
    assert [e.media_id for e in result.entries] == [
        "synthetic-item/t0.mp3",
        "synthetic-item/t1.mp3",
    ]
    assert result.kind is MediaKind.AUDIO
    assert result.suggested_preset is Preset.AUDIO_BEST


def test_inspect_inline_entries_with_their_own_page_use_it(tmp_path: Path) -> None:
    url = "https://example.org/album/1"
    entry = {**audio_only_info(), "webpage_url": "https://example.org/track/7"}
    world = World({url: playlist_info(0, entries=[entry], webpage_url=url)})

    result = world.engine().inspect(url, _settings(tmp_path))

    assert result.entries[0].url == "https://example.org/track/7"


def test_inspect_audio_first_collection_is_music(tmp_path: Path) -> None:
    url = "https://soundcloud.com/synthetic-artist/sets/synthetic-set"
    world = World({url: playlist_info(2, extractor_key="SoundcloudSet")})

    result = world.engine().inspect(url, _settings(tmp_path))

    assert result.kind is MediaKind.MUSIC
    assert result.suggested_preset is Preset.AUDIO_BEST


def test_inspect_empty_collection_fails(tmp_path: Path) -> None:
    url = "https://www.youtube.com/playlist?list=PLsynthetic"
    world = World({url: playlist_info(0)})

    with pytest.raises(EngineError) as info:
        world.engine().inspect(url, _settings(tmp_path))

    assert info.value.code is ErrorCode.UNAVAILABLE


def test_inspect_nothing_extracted_fails(tmp_path: Path) -> None:
    world = World({YT: None})

    with pytest.raises(EngineError) as info:
        world.engine().inspect(YT, _settings(tmp_path))

    assert info.value.code is ErrorCode.UNAVAILABLE


@pytest.mark.parametrize(
    ("message", "code"),
    [
        (
            "ERROR: [youtube] synthetic01: Sign in to confirm you’re not a bot. Use --cookies",
            ErrorCode.BOT_CHECK,
        ),
        ("ERROR: Unsupported URL: https://example.org/page", ErrorCode.UNSUPPORTED_URL),
        ("ERROR: [youtube] synthetic01: Video unavailable", ErrorCode.UNAVAILABLE),
        ("ERROR: [vimeo] 1: HTTP Error 429: Too Many Requests", ErrorCode.RATE_LIMITED),
        ("ERROR: [instagram] x: There is no video in this post", ErrorCode.UNKNOWN),
    ],
)
def test_inspect_maps_ytdlp_errors(tmp_path: Path, message: str, code: ErrorCode) -> None:
    world = World({YT: DownloadError(message)})

    with pytest.raises(EngineError) as info:
        world.engine().inspect(YT, _settings(tmp_path))

    assert info.value.code is code
    assert not info.value.message.startswith("ERROR:")


def test_collection_type_detects_albums_and_channel_urls() -> None:
    assert collection_type({"album": "X"}, "https://bandcamp.com/a", nested=False) == "album"
    assert collection_type({}, "https://www.youtube.com/channel/UC1", nested=False) == "channel"
    assert (
        collection_type({}, "https://www.youtube.com/playlist?list=1", nested=False) == "playlist"
    )


def test_available_heights_ignores_audio_and_unknown_heights() -> None:
    info = {"formats": [*_video_formats(), {"ext": "mp4", "vcodec": "avc1", "height": None}]}
    assert available_heights(info) == [1080, 720, 360]


# --------------------------------------------------------------------------- plan


@pytest.mark.parametrize(
    ("preset", "info", "platform", "expected"),
    [
        (Preset.AUTO, video_info(), "youtube", (Preset.VIDEO_BEST, MediaKind.VIDEO, False)),
        (Preset.AUTO, song_info(), "youtube", (Preset.AUDIO_BEST, MediaKind.MUSIC, True)),
        (Preset.AUTO, audio_only_info(), "archive", (Preset.AUDIO_BEST, MediaKind.AUDIO, False)),
        (Preset.AUTO, video_info(), "soundcloud", (Preset.AUDIO_BEST, MediaKind.MUSIC, True)),
        (Preset.AUDIO_MP3, video_info(), "youtube", (Preset.AUDIO_MP3, MediaKind.AUDIO, False)),
        (Preset.AUDIO_BEST, song_info(), "youtube", (Preset.AUDIO_BEST, MediaKind.MUSIC, False)),
        (Preset.VIDEO_BEST, song_info(), "youtube", (Preset.VIDEO_BEST, MediaKind.VIDEO, False)),
        (
            Preset.VIDEO_COMPAT,
            video_info(),
            "soundcloud",
            (Preset.VIDEO_COMPAT, MediaKind.VIDEO, False),
        ),
    ],
)
def test_plan_download_resolves_auto_and_kind(
    preset: Preset,
    info: dict[str, Any],
    platform: str,
    expected: tuple[Preset, MediaKind, bool],
) -> None:
    assert plan_download(preset, info, platform) == expected


# --------------------------------------------------------------------------- download (fake)


def test_download_video_builds_target_and_reports(tmp_path: Path) -> None:
    # Arrange
    world = World({YT: video_info()})
    updates: list[ProgressUpdate] = []
    ctx = _ctx(tmp_path, updates=updates)

    # Act
    items = world.engine().download(ctx)

    # Assert
    root = (tmp_path / "lib").resolve()
    expected = root / "Videos/youtube/Test Channel/Synthetic 100% Clip [synthetic01].mp4"
    assert [Path(i.file_path) for i in items] == [expected]
    assert expected.read_bytes() == b"media"
    ydl = world.ydl
    stem = str(root / "Videos/youtube/Test Channel/Synthetic 100%% Clip [synthetic01]")
    assert ydl.params["outtmpl"]["default"] == f"{stem}.%(ext)s"
    assert ydl.format_spec == "bv*+ba/b"
    assert ydl.params["merge_output_format"] == "mp4/mkv"
    assert ydl.processors == [
        "FFmpegThumbnailsConvertorPP@before_dl",
        "FFmpegVideoRemuxerPP@post_process",
        "FFmpegMetadataPP@post_process",
        "EmbedThumbnailPP@post_process",
    ]
    item = items[0]
    assert item.kind is MediaKind.VIDEO
    assert item.platform == "youtube"
    assert item.source_url == YT
    assert item.media_id == "synthetic01"
    assert item.title == "Synthetic 100% Clip"
    assert item.uploader == "Test Channel"
    assert (item.width, item.height) == (1920, 1080)
    assert (item.vcodec, item.acodec) == ("avc1.640028", "mp4a.40.2")
    assert item.duration == 61.0
    assert item.release_year == 2024
    assert item.thumbnail_path == str(tmp_path / "thumbs" / "job-1.jpg")
    assert world.thumb_calls == [(THUMB, tmp_path / "thumbs", "job-1")]
    assert updates[0].phase is JobPhase.RESOLVING
    assert any(u.title == "Synthetic 100% Clip" and u.thumbnail == THUMB for u in updates)
    assert updates[-1] == ProgressUpdate(phase=JobPhase.DONE, progress=1.0)


def test_download_never_overwrites_an_existing_file(tmp_path: Path) -> None:
    world = World({YT: video_info()})
    folder = tmp_path / "lib/Videos/youtube/Test Channel"
    folder.mkdir(parents=True)
    (folder / "Synthetic 100% Clip [synthetic01].mkv").write_bytes(b"old")
    (folder / "Synthetic 100% Clip [synthetic01] (2).webm").write_bytes(b"old")

    items = world.engine().download(_ctx(tmp_path))

    assert Path(items[0].file_path).name == "Synthetic 100% Clip [synthetic01] (3).mp4"
    assert (folder / "Synthetic 100% Clip [synthetic01].mkv").read_bytes() == b"old"


def test_partial_files_of_the_same_media_do_not_block_its_name(tmp_path: Path) -> None:
    # The name carries the id: these files can only be this video's, so a retry resumes.
    target = tmp_path / "Song [abc]"
    tmp_path.joinpath("Song [abc].f251.webm.part").write_bytes(b"x")
    tmp_path.joinpath("Song [abc].jpg").write_bytes(b"x")

    assert claim_target("job-1", target, "abc") == target


@pytest.mark.parametrize("leftover", ["Song.f251.webm.part", "Song.en.vtt", "Song.jpg"])
def test_any_file_blocks_a_name_without_the_media_id(tmp_path: Path, leftover: str) -> None:
    # Another song with the same name left these: never resume or consume them.
    tmp_path.joinpath(leftover).write_bytes(b"user data")

    assert claim_target("job-1", tmp_path / "Song", "abc") == tmp_path / "Song (2)"
    assert tmp_path.joinpath(leftover).read_bytes() == b"user data"


@pytest.mark.parametrize("media_id", [None, "", "zzz"])
def test_a_name_is_only_resumable_when_it_carries_this_media_id(
    tmp_path: Path, media_id: str | None
) -> None:
    tmp_path.joinpath("Song [abc].mp4.part").write_bytes(b"x")

    claimed = claim_target("job-1", tmp_path / "Song [abc]", media_id)

    assert claimed == tmp_path / "Song [abc] (2)"


def test_a_dangling_symlink_counts_as_a_finished_file(tmp_path: Path) -> None:
    tmp_path.joinpath("Song [abc].mp4").symlink_to(tmp_path / "gone.mp4")

    assert claim_target("job-1", tmp_path / "Song [abc]", "abc") == tmp_path / "Song [abc] (2)"


def test_a_target_claimed_by_a_running_job_is_not_reused(tmp_path: Path) -> None:
    target = tmp_path / "Song [abc]"

    first = claim_target("job-a", target, "abc")
    second = claim_target("job-b", target, "abc")

    assert first == target
    assert second == tmp_path / "Song [abc] (2)"


class _RacingYDL(FakeYDL):
    """Job A writes its file only after job B chose its target; then B fails."""

    a_running = threading.Event()
    b_chose = threading.Event()
    a_done = threading.Event()

    def process_ie_result(self, info: dict[str, Any], download: bool = True) -> dict[str, Any]:
        if self.world.instances.index(self) == 0:  # job A
            type(self).a_running.set()
            assert type(self).b_chose.wait(5)
            try:
                return super().process_ie_result(info, download)
            finally:
                type(self).a_done.set()
        type(self).b_chose.set()  # job B
        assert type(self).a_done.wait(5)
        stem = self.params["outtmpl"]["default"].removesuffix(".%(ext)s").replace("%%", "%")
        Path(f"{stem}.f1.mp4.part").write_bytes(b"b")
        self._report_files([f"{stem}.f1.mp4.part", f"{stem}.jpg"])
        Path(f"{stem}.jpg").write_bytes(b"b")
        raise DownloadError("ERROR: unable to download video data: HTTP Error 403")


def test_same_video_in_two_jobs_never_deletes_the_other_jobs_file(tmp_path: Path) -> None:
    # Arrange: the same video queued twice; B starts before A finishes, then B fails.
    world = World({YT: video_info()})
    engine = YtDlpEngine(
        ydl_factory=lambda params: _RacingYDL(params, world),
        thumbnail_saver=lambda url, folder, name: None,
    )
    results: dict[str, Any] = {}

    def run(job_id: str) -> None:
        try:
            results[job_id] = engine.download(replace(_ctx(tmp_path), job_id=job_id))
        except EngineError as exc:
            results[job_id] = exc

    thread_a = threading.Thread(target=run, args=("job-a",))
    thread_b = threading.Thread(target=run, args=("job-b",))

    # Act
    thread_a.start()
    assert _RacingYDL.a_running.wait(5)
    thread_b.start()
    thread_a.join()
    thread_b.join()

    # Assert: A's finished file survives B's failure cleanup; B used its own name.
    a_file = Path(results["job-a"][0].file_path)
    assert a_file.read_bytes() == b"media"
    assert isinstance(results["job-b"], EngineError)
    names = sorted(p.name for p in a_file.parent.iterdir())
    assert names == [
        "Synthetic 100% Clip [synthetic01] (2).f1.mp4.part",
        "Synthetic 100% Clip [synthetic01].mp4",
    ]


def test_failure_cleanup_only_removes_files_this_job_wrote(tmp_path: Path) -> None:
    # Arrange: another job finishes "<our stem>. Part 2.mp4" while we download.
    world = World({YT: video_info()})
    world.side_files = ["jpg"]
    world.fail_with = DownloadError("ERROR: unable to download video data: HTTP Error 404")
    foreign: list[Path] = []

    def other_job_finishes(stem: Path) -> None:
        path = stem.with_name(f"{stem.name}. Part 2.mp4")
        path.write_bytes(b"other job")
        foreign.append(path)

    world.during = other_job_finishes

    # Act
    with pytest.raises(EngineError):
        world.engine().download(_ctx(tmp_path))

    # Assert
    folder = tmp_path / "lib/Videos/youtube/Test Channel"
    assert [p.name for p in folder.iterdir()] == [foreign[0].name]
    assert foreign[0].read_bytes() == b"other job"


@pytest.mark.parametrize("converted", ["mp3", "orig.m4a"])
def test_cancel_during_a_renaming_post_processor_removes_its_output(
    tmp_path: Path, converted: str
) -> None:
    # Arrange: like yt-dlp's ExtractAudio, the hooks only ever see the pre-run path;
    # the cancel lands on its "finished" hook, after ffmpeg wrote the new file.
    world = World({YT: video_info()})
    world.ext = "m4a"
    cancel = threading.Event()

    def extract_audio(stem: Path) -> None:
        source = stem.with_name(f"{stem.name}.m4a")
        source.write_bytes(b"audio")
        info = {"filepath": str(source)}
        hooks = world.ydl.params["postprocessor_hooks"]
        for hook in hooks:
            hook({"status": "started", "postprocessor": "ExtractAudio", "info_dict": info})
        stem.with_name(f"{stem.name}.{converted}").write_bytes(b"converted")
        cancel.set()
        for hook in hooks:
            hook({"status": "finished", "postprocessor": "ExtractAudio", "info_dict": info})

    world.during = extract_audio
    folder = tmp_path / "lib/Audio/youtube/Test Channel"
    folder.mkdir(parents=True)
    kept = folder / "Synthetic 100% Clip [synthetic01] (2).mp3"
    kept.write_bytes(b"not ours")

    # Act
    with pytest.raises(JobCancelledError):
        world.engine().download(_ctx(tmp_path, preset=Preset.AUDIO_BEST, cancel_event=cancel))

    # Assert: nothing of this job is left, so a retry gets the same name.
    assert [p.name for p in folder.iterdir()] == [kept.name]
    world.during = None
    retry = world.engine().download(_ctx(tmp_path, preset=Preset.AUDIO_BEST))
    assert Path(retry[0].file_path).name == "Synthetic 100% Clip [synthetic01].m4a"


@pytest.mark.parametrize("sidecar", ["en.vtt", "jpg", "f1.mp4.part"])
def test_download_without_the_id_in_the_name_never_reuses_another_files_sidecars(
    tmp_path: Path, sidecar: str
) -> None:
    # Arrange: a user's (or another video's) file with exactly the rendered name.
    world = World({YT: video_info()})
    settings = _settings(tmp_path, templates={"video": "Videos/{title}"})
    folder = tmp_path / "lib/Videos"
    folder.mkdir(parents=True)
    theirs = folder / f"Synthetic 100% Clip.{sidecar}"
    theirs.write_bytes(b"user data")

    # Act
    items = world.engine().download(_ctx(tmp_path, settings=settings))

    # Assert
    assert Path(items[0].file_path).name == "Synthetic 100% Clip (2).mp4"
    assert theirs.read_bytes() == b"user data"


def test_failure_without_the_id_in_the_name_drops_partials_it_cannot_resume(
    tmp_path: Path,
) -> None:
    # Arrange: a template without {id}: a kept .part would only block the retry.
    world = World({YT: video_info()})
    world.side_files = ["f1.mp4.part"]
    world.fail_with = DownloadError("ERROR: unable to download video data: HTTP Error 404")
    settings = _settings(tmp_path, templates={"video": "Videos/{title}"})

    # Act
    with pytest.raises(EngineError):
        world.engine().download(_ctx(tmp_path, settings=settings))
    world.fail_with, world.side_files = None, []
    items = world.engine().download(_ctx(tmp_path, settings=settings))

    # Assert
    assert Path(items[0].file_path).name == "Synthetic 100% Clip.mp4"
    assert [p.name for p in Path(items[0].file_path).parent.iterdir()] == [
        "Synthetic 100% Clip.mp4"
    ]


def test_download_music_uses_track_metadata_and_music_format(tmp_path: Path) -> None:
    # Arrange
    world = World({YT: song_info()})
    world.ext = "mp3"
    world.download_fields = {"acodec": "opus", "vcodec": "none"}
    settings = _settings(tmp_path, music_format="mp3", sponsorblock="remove")

    # Act
    items = world.engine().download(_ctx(tmp_path, settings=settings))

    # Assert
    item = items[0]
    assert item.kind is MediaKind.MUSIC
    assert Path(item.file_path).relative_to((tmp_path / "lib").resolve()) == Path(
        "Music/Imaginary Band/Nowhere Album/03 - Made Up Song.mp3"
    )
    assert world.ydl.format_spec == "ba/b"
    assert world.ydl.params["final_ext"] == "mp3"
    assert "FFmpegExtractAudioPP@post_process" in world.ydl.processors
    assert not any(p.startswith("SponsorBlock") for p in world.ydl.processors)
    assert (item.artist, item.album, item.track_number) == ("Imaginary Band", "Nowhere Album", 3)
    assert item.release_year == 2021
    assert item.acodec == "mp3"
    assert (item.width, item.height, item.vcodec) == (None, None, None)


def test_download_explicit_audio_best_on_a_video_is_audio(tmp_path: Path) -> None:
    world = World({YT: video_info()})
    world.ext = "m4a"

    items = world.engine().download(_ctx(tmp_path, preset=Preset.AUDIO_BEST))

    item = items[0]
    assert item.kind is MediaKind.AUDIO
    assert "/Audio/youtube/Test Channel/" in item.file_path
    assert item.acodec == "mp4a.40.2"


def test_download_playlist_title_reaches_templates(tmp_path: Path) -> None:
    world = World({YT: video_info()})
    templates = {"video": "Videos/{playlist}/{title}"}
    settings = _settings(tmp_path, templates=templates)
    ctx = replace(_ctx(tmp_path, settings=settings), playlist_title="Mix")

    items = world.engine().download(ctx)

    assert "/Videos/Mix/Synthetic 100% Clip.mp4" in items[0].file_path


def test_download_live_stream_is_refused(tmp_path: Path) -> None:
    world = World({YT: video_info(live_status="is_live")})

    with pytest.raises(EngineError) as info:
        world.engine().download(_ctx(tmp_path))

    assert info.value.code is ErrorCode.LIVE_NOT_SUPPORTED
    assert not (tmp_path / "lib").exists()


def test_download_collection_child_picks_its_entry(tmp_path: Path) -> None:
    url = "https://archive.org/details/synthetic-item"
    entries = [
        {**audio_only_info(), "id": f"synthetic-item/t{i}.mp3", "title": f"Track {i}"}
        for i in range(3)
    ]
    world = World({url: playlist_info(0, entries=entries, extractor_key="ArchiveOrg")})
    world.ext = "mp3"
    entry = EntryMeta(url=url, media_id="synthetic-item/t1.mp3", title="Track 1")

    items = world.engine().download(_ctx(tmp_path, url=url, entry=entry))

    assert items[0].title == "Track 1"
    assert items[0].media_id == "synthetic-item/t1.mp3"
    assert items[0].kind is MediaKind.AUDIO


def test_download_collection_stub_entry_is_extracted(tmp_path: Path) -> None:
    url = "https://www.youtube.com/playlist?list=PLsynthetic"
    stub_url = "https://www.youtube.com/watch?v=vid00000001"
    world = World({url: playlist_info(1, entries=[_stub(1)]), stub_url: video_info(id="vid1")})

    items = world.engine().download(_ctx(tmp_path, url=url))

    assert world.extracted == [url, stub_url]
    assert items[0].media_id == "vid1"


def test_download_collection_without_entry_is_refused(tmp_path: Path) -> None:
    url = "https://www.youtube.com/playlist?list=PLsynthetic"
    world = World({url: playlist_info(3)})

    with pytest.raises(EngineError) as info:
        world.engine().download(_ctx(tmp_path, url=url))

    assert info.value.code is ErrorCode.UNSUPPORTED_URL


def test_download_progress_counts_requested_formats(tmp_path: Path) -> None:
    world = World({YT: video_info()})
    world.statuses = [
        {
            "status": "downloading",
            "downloaded_bytes": 50,
            "total_bytes": 100,
            "info_dict": {"requested_formats": [{}, {}]},
        },
    ]
    updates: list[ProgressUpdate] = []

    world.engine().download(_ctx(tmp_path, updates=updates))

    downloading = [u for u in updates if u.phase is JobPhase.DOWNLOADING and u.progress]
    assert downloading[0].progress == pytest.approx(0.25)


def test_download_cancel_removes_partial_files(tmp_path: Path) -> None:
    # Arrange: a cancel arrives while yt-dlp is downloading.
    world = World({YT: video_info()})
    world.side_files = ["f1.mp4.part", "webp", "es.vtt"]
    world.statuses = [
        {"status": "downloading", "downloaded_bytes": n, "total_bytes": 9} for n in (1, 2)
    ]
    cancel = threading.Event()
    folder = tmp_path / "lib/Videos/youtube/Test Channel"
    folder.mkdir(parents=True)
    unrelated = folder / "Other video [x].mp4"
    unrelated.write_bytes(b"keep")
    stale = folder / "Synthetic 100% Clip [synthetic01].f2.webm.part"
    stale.write_bytes(b"stale")

    def report(update: ProgressUpdate) -> None:
        if update.phase is JobPhase.DOWNLOADING and update.downloaded_bytes is not None:
            cancel.set()

    ctx = replace(_ctx(tmp_path, cancel_event=cancel), report=report)

    # Act
    with pytest.raises(JobCancelledError):
        world.engine().download(ctx)

    # Assert: everything this job wrote is gone; files it did not write are untouched.
    assert sorted(p.name for p in folder.iterdir()) == sorted([unrelated.name, stale.name])


def test_download_cancel_prunes_empty_folders(tmp_path: Path) -> None:
    world = World({YT: video_info()})
    world.side_files = ["f1.mp4.part"]
    world.fail_with = JobCancelledError()

    with pytest.raises(JobCancelledError):
        world.engine().download(_ctx(tmp_path))

    assert not (tmp_path / "lib/Videos").exists()


def test_download_cancel_event_wins_over_wrapped_errors(tmp_path: Path) -> None:
    world = World({YT: video_info()})
    cancel = threading.Event()
    cancel.set()
    world.fail_with = DownloadError("ERROR: interrupted")

    with pytest.raises(JobCancelledError):
        world.engine().download(_ctx(tmp_path, cancel_event=cancel))


def test_download_failure_keeps_partials_and_removes_leftovers(tmp_path: Path) -> None:
    world = World({YT: video_info()})
    world.side_files = ["f1.mp4.part", "jpg"]
    world.fail_with = DownloadError("ERROR: unable to download video data: HTTP Error 404")

    with pytest.raises(EngineError) as info:
        world.engine().download(_ctx(tmp_path))

    folder = tmp_path / "lib/Videos/youtube/Test Channel"
    assert info.value.code is ErrorCode.UNAVAILABLE
    assert [p.name for p in folder.iterdir()] == ["Synthetic 100% Clip [synthetic01].f1.mp4.part"]


def test_download_maps_extraction_errors(tmp_path: Path) -> None:
    world = World({YT: DownloadError("ERROR: [youtube] x: Sign in to confirm you're not a bot")})

    with pytest.raises(EngineError) as info:
        world.engine().download(_ctx(tmp_path))

    assert info.value.code is ErrorCode.BOT_CHECK


def test_download_refuses_when_already_cancelled(tmp_path: Path) -> None:
    world = World({YT: video_info()})
    cancel = threading.Event()
    cancel.set()

    with pytest.raises(JobCancelledError):
        world.engine().download(_ctx(tmp_path, cancel_event=cancel))

    assert world.instances == []


def test_download_without_reported_file_fails(tmp_path: Path) -> None:
    class NoFileYDL(FakeYDL):
        def process_ie_result(self, info: dict[str, Any], download: bool = True) -> dict[str, Any]:
            return {**info, "requested_downloads": [{}]}

    world = World({YT: video_info()})
    engine = YtDlpEngine(
        ydl_factory=lambda params: NoFileYDL(params, world), thumbnail_saver=lambda *a: None
    )

    with pytest.raises(EngineError) as info:
        engine.download(_ctx(tmp_path))

    assert info.value.code is ErrorCode.UNKNOWN


# --------------------------------------------------------------------------- thumbnails


@respx.mock
def test_save_thumbnail_writes_image(tmp_path: Path) -> None:
    respx.get(THUMB).mock(
        return_value=httpx.Response(200, headers={"content-type": "image/jpeg"}, content=b"jpg")
    )

    saved = save_thumbnail(THUMB, tmp_path / "thumbs", "job/1")

    assert saved is not None
    assert Path(saved).name == "job-1.jpg"
    assert Path(saved).read_bytes() == b"jpg"


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, headers={"content-type": "text/html"}, content=b"<html>"),
        httpx.Response(404, headers={"content-type": "image/png"}, content=b""),
        httpx.Response(200, headers={"content-type": "image/png"}, content=b"x" * (5 * 2**20 + 1)),
        httpx.Response(
            200,
            headers={"content-type": "image/webp"},
            content=iter([b"x" * 2**20 for _ in range(6)]),  # no Content-Length
        ),
    ],
    ids=["html", "404", "declared-too-big", "streamed-too-big"],
)
@respx.mock
def test_save_thumbnail_rejects_bad_responses(tmp_path: Path, response: httpx.Response) -> None:
    respx.get(THUMB).mock(return_value=response)

    assert save_thumbnail(THUMB, tmp_path, "job") is None
    assert list(tmp_path.iterdir()) == []


@respx.mock
def test_save_thumbnail_never_raises_on_network_errors(tmp_path: Path) -> None:
    respx.get(THUMB).mock(side_effect=httpx.ConnectError("boom"))

    assert save_thumbnail(THUMB, tmp_path, "job") is None


@pytest.mark.parametrize("url", [None, "", "file:///etc/passwd", "ftp://x/y.jpg"])
def test_save_thumbnail_ignores_non_http_urls(tmp_path: Path, url: str | None) -> None:
    assert save_thumbnail(url, tmp_path, "job") is None


def test_save_thumbnail_survives_unwritable_folder(tmp_path: Path) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("not a folder")
    with respx.mock:
        respx.get(THUMB).mock(
            return_value=httpx.Response(200, headers={"content-type": "image/png"}, content=b"p")
        )
        assert save_thumbnail(THUMB, blocker / "thumbs", "job") is None


# --------------------------------------------------------------------------- local integration

FFMPEG = shutil.which("ffmpeg") and shutil.which("ffprobe")
needs_ffmpeg = pytest.mark.skipif(not FFMPEG, reason="ffmpeg/ffprobe not installed")


def _ffmpeg(*args: str) -> None:
    subprocess.run(["ffmpeg", "-v", "error", "-y", *args], check=True)


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        return None


@pytest.fixture(scope="module")
def media_server(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    """Synthetic media (ffmpeg test patterns + sine tones) served from 127.0.0.1."""
    if not FFMPEG:
        pytest.skip("ffmpeg/ffprobe not installed")
    folder = tmp_path_factory.mktemp("media")
    pattern = ["-f", "lavfi", "-i"]
    _ffmpeg(
        *pattern,
        "testsrc=size=320x240:rate=25",
        "-t",
        "2",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-an",
        str(folder / "v240.mp4"),
    )
    _ffmpeg(
        *pattern,
        "testsrc=size=640x480:rate=25",
        "-t",
        "2",
        "-c:v",
        "libvpx-vp9",
        "-b:v",
        "200k",
        "-an",
        str(folder / "v480.webm"),
    )
    _ffmpeg(*pattern, "sine=frequency=440:duration=2", "-c:a", "aac", str(folder / "a.m4a"))
    _ffmpeg(*pattern, "sine=frequency=440:duration=2", "-c:a", "libopus", str(folder / "a.webm"))
    _ffmpeg(*pattern, "sine=frequency=330:duration=1", str(folder / "tone.wav"))
    _ffmpeg(*pattern, "color=c=red:s=64x64", "-frames:v", "1", str(folder / "cover.png"))
    handler = functools.partial(_QuietHandler, directory=str(folder))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def _local_info(base: str, *, wav_only: bool = False) -> dict[str, Any]:
    if wav_only:
        formats: list[dict[str, Any]] = [
            {
                "format_id": "wav",
                "url": f"{base}/tone.wav",
                "ext": "wav",
                "vcodec": "none",
                "acodec": "pcm_s16le",
            },
        ]
    else:
        formats = [
            {
                "format_id": "v240",
                "url": f"{base}/v240.mp4",
                "ext": "mp4",
                "vcodec": "avc1.42c00d",
                "acodec": "none",
                "height": 240,
                "width": 320,
                "tbr": 50,
            },
            {
                "format_id": "v480",
                "url": f"{base}/v480.webm",
                "ext": "webm",
                "vcodec": "vp9",
                "acodec": "none",
                "height": 480,
                "width": 640,
                "tbr": 200,
            },
            {
                "format_id": "a-aac",
                "url": f"{base}/a.m4a",
                "ext": "m4a",
                "vcodec": "none",
                "acodec": "mp4a.40.2",
                "abr": 64,
            },
            {
                "format_id": "a-opus",
                "url": f"{base}/a.webm",
                "ext": "webm",
                "vcodec": "none",
                "acodec": "opus",
                "abr": 96,
            },
        ]
    return {
        "id": "local01",
        "title": "Local Synthetic 50% Test",
        "uploader": "Local Channel",
        "extractor": "localtest",
        "extractor_key": "LocalTest",
        "webpage_url": "https://videos.example.org/watch/local01",
        "duration": 2.0,
        "thumbnail": f"{base}/cover.png",
        "thumbnails": [{"url": f"{base}/cover.png", "id": "0"}],
        "formats": formats,
    }


def _local_engine(base: str, *, wav_only: bool = False) -> YtDlpEngine:
    class LocalYDL(yt_dlp.YoutubeDL):  # type: ignore[misc]
        def extract_info(self, url: str, download: bool = True, **kwargs: Any) -> Any:
            return self.process_ie_result(_local_info(base, wav_only=wav_only), download=False)

    return YtDlpEngine(ydl_factory=LocalYDL)


def _probe(path: str) -> dict[str, Any]:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", path],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    data: dict[str, Any] = json.loads(out)
    return data


def _title_tag(probe: dict[str, Any]) -> str | None:
    """Container tags (MP4/MKV/MP3) or stream tags (Ogg/Opus/FLAC vorbis comments)."""
    for tags in [probe["format"].get("tags", {}), *(s.get("tags", {}) for s in probe["streams"])]:
        for key, value in tags.items():
            if key.lower() == "title":
                return str(value)
    return None


def _streams(probe: dict[str, Any]) -> list[tuple[str, str, int]]:
    return [
        (s["codec_type"], s["codec_name"], s.get("disposition", {}).get("attached_pic", 0))
        for s in probe["streams"]
    ]


LOCAL_URL = "https://videos.example.org/watch/local01"


@needs_ffmpeg
@pytest.mark.parametrize(
    ("preset", "options", "ext", "streams"),
    [
        (
            Preset.VIDEO_BEST,
            JobOptions(),
            ".mkv",  # VP9 + Opus do not fit MP4 -> MKV, nothing re-encoded
            [("video", "vp9", 0), ("audio", "opus", 0), ("video", "mjpeg", 1)],
        ),
        (
            Preset.VIDEO_BEST,
            JobOptions(max_height=360),
            ".mkv",
            [("video", "h264", 0), ("audio", "opus", 0), ("video", "mjpeg", 1)],
        ),
        (
            Preset.VIDEO_COMPAT,
            JobOptions(),
            ".mp4",
            [("video", "h264", 0), ("audio", "aac", 0), ("video", "mjpeg", 1)],
        ),
        (Preset.AUDIO_BEST, JobOptions(), ".opus", [("audio", "opus", 0), ("video", "mjpeg", 1)]),
        (Preset.AUDIO_MP3, JobOptions(), ".mp3", [("audio", "mp3", 0), ("video", "mjpeg", 1)]),
    ],
)
def test_real_ytdlp_downloads_each_preset(
    tmp_path: Path,
    media_server: str,
    preset: Preset,
    options: JobOptions,
    ext: str,
    streams: list[tuple[str, str, int]],
) -> None:
    # Act
    items = _local_engine(media_server).download(
        _ctx(tmp_path, url=LOCAL_URL, preset=preset, options=options)
    )

    # Assert
    item = items[0]
    path = Path(item.file_path)
    assert path.suffix == ext
    assert path.name == f"Local Synthetic 50% Test [local01]{ext}"
    probe = _probe(item.file_path)
    assert _streams(probe) == streams
    assert float(probe["format"]["duration"]) > 1.5
    assert _title_tag(probe) == "Local Synthetic 50% Test"
    if preset is Preset.AUDIO_MP3:
        assert int(probe["streams"][0]["bit_rate"]) == 320_000
    assert sorted(p.name for p in path.parent.iterdir()) == [path.name]  # no leftovers
    assert item.thumbnail_path is not None and Path(item.thumbnail_path).suffix == ".png"


@needs_ffmpeg
def test_real_ytdlp_audio_best_turns_wav_into_flac(tmp_path: Path, media_server: str) -> None:
    engine = _local_engine(media_server, wav_only=True)

    items = engine.download(_ctx(tmp_path, url=LOCAL_URL, preset=Preset.AUDIO_BEST))

    path = Path(items[0].file_path)
    assert path.suffix == ".flac"
    assert _streams(_probe(str(path))) == [("audio", "flac", 0), ("video", "mjpeg", 1)]
    assert items[0].acodec == "flac"


@needs_ffmpeg
def test_real_ytdlp_cancel_leaves_no_files(tmp_path: Path, media_server: str) -> None:
    cancel = threading.Event()

    def report(update: ProgressUpdate) -> None:
        if update.phase is JobPhase.DOWNLOADING and update.downloaded_bytes is not None:
            cancel.set()

    ctx = replace(_ctx(tmp_path, url=LOCAL_URL, cancel_event=cancel), report=report)

    with pytest.raises(JobCancelledError):
        _local_engine(media_server).download(ctx)

    library = tmp_path / "lib"
    assert not library.exists() or [p for p in library.rglob("*") if p.is_file()] == []


@needs_ffmpeg
def test_real_ytdlp_cancel_after_extract_audio_leaves_no_mp3(
    tmp_path: Path, media_server: str
) -> None:
    # Arrange: Cancel lands while ffmpeg converts to mp3 (seen at ExtractAudio's
    # "finished" hook, whose info still names the pre-conversion file).
    cancel = threading.Event()

    def cancel_after_extract_audio(status: dict[str, Any]) -> None:
        if status.get("postprocessor") == "ExtractAudio" and status.get("status") == "finished":
            cancel.set()

    engine = _local_engine(media_server)
    make_ydl = engine._factory

    def factory(params: dict[str, Any]) -> Any:
        hooks = [cancel_after_extract_audio, *params["postprocessor_hooks"]]
        return make_ydl({**params, "postprocessor_hooks": hooks})

    engine._factory = factory
    ctx = _ctx(tmp_path, url=LOCAL_URL, preset=Preset.AUDIO_MP3, cancel_event=cancel)

    # Act
    with pytest.raises(JobCancelledError):
        engine.download(ctx)
    files_after_cancel = [p for p in (tmp_path / "lib").rglob("*") if p.is_file()]
    retry = _local_engine(media_server).download(
        _ctx(tmp_path, url=LOCAL_URL, preset=Preset.AUDIO_MP3)
    )

    # Assert
    assert cancel.is_set()
    assert files_after_cancel == []
    assert Path(retry[0].file_path).name == "Local Synthetic 50% Test [local01].mp3"


# --------------------------------------------------------------------------- network

ARCHIVE_ITEM = "https://archive.org/details/PachelbelTemaDelCanonEnReArregloParaFlautas_188"
"""CC0 (creativecommons.org/publicdomain/zero/1.0) flute arrangement, two ~10 s MP3s."""
YOUTUBE_OPEN_MOVIE = "https://www.youtube.com/watch?v=aqz-KE-bpKQ"
"""Big Buck Bunny, Blender Foundation (CC BY 3.0)."""


@pytest.mark.network
def test_network_archive_org_collection_and_download(tmp_path: Path) -> None:
    # Arrange
    engine = YtDlpEngine()
    settings = _settings(tmp_path)

    # Act
    result = engine.inspect(ARCHIVE_ITEM, settings)
    ctx = replace(
        _ctx(tmp_path, url=result.entries[0].url, settings=settings),
        entry=result.entries[0],
        playlist_title=result.title,
    )
    items = engine.download(ctx)

    # Assert
    assert result.is_collection is True
    assert result.entry_count == 2
    assert result.kind is MediaKind.AUDIO
    item = items[0]
    path = Path(item.file_path)
    assert path.is_file() and path.suffix == ".mp3"
    assert item.kind is MediaKind.AUDIO and item.platform == "archive"
    probe = _probe(item.file_path)
    assert float(probe["format"]["duration"]) > 0
    assert _title_tag(probe) == result.entries[0].title


@pytest.mark.network
def test_network_youtube_inspect_is_bot_check_or_success(tmp_path: Path) -> None:
    """This machine's IP is blocked by YouTube; the mapping must say so (or it works)."""
    try:
        result = YtDlpEngine().inspect(YOUTUBE_OPEN_MOVIE, _settings(tmp_path))
    except EngineError as error:
        assert error.code is ErrorCode.BOT_CHECK, error.message
    else:
        assert result.title and result.kind is MediaKind.VIDEO


def test_uploader_skips_email_addresses_and_uses_creator() -> None:
    from downloady.engines.ytdlp import _uploader

    archive_like = {"uploader": "someone@example.com", "creator": "Paramount Pictures"}

    assert _uploader(archive_like) == "Paramount Pictures"
    assert _uploader({"uploader": "a@b.org"}) is None
    assert _uploader({"uploader": "Blender", "channel": "Blender Studio"}) == "Blender"


@pytest.mark.parametrize("ext", ["pdf", "jpg", "png", "zip", "unknown_video"])
def test_inspect_rejects_files_that_are_not_video_or_audio(tmp_path: Path, ext: str) -> None:
    """yt-dlp's generic/Commons extractors return PDFs and pictures as "videos"; those must
    go to the gallery/direct engines instead of the video pipeline (which would remux them)."""
    url = f"https://files.example/thing.{ext}"
    info = {
        "id": "thing",
        "title": "thing",
        "extractor_key": "Generic",
        "webpage_url": url,
        "url": url,
        "ext": ext,
        "direct": True,
    }
    world = World({url: info})
    # (also covered: yt-dlp reports a direct PDF as ext "unknown_video")

    with pytest.raises(EngineError) as caught:
        world.engine().inspect(url, _settings(tmp_path))

    assert caught.value.code is ErrorCode.UNSUPPORTED_URL


def test_inspect_keeps_unknown_formats_when_one_is_media(tmp_path: Path) -> None:
    info = video_info()
    info["formats"] = [*info["formats"], {"format_id": "sb0", "ext": "mhtml"}]
    world = World({YT: info})

    assert world.engine().inspect(YT, _settings(tmp_path)).kind is MediaKind.VIDEO
