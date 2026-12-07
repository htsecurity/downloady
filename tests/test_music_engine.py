from __future__ import annotations

import logging
import shutil
import subprocess
import threading
from pathlib import Path
from typing import Any, ClassVar

import httpx
import pytest
import respx
from mutagen.oggopus import OggOpus

from downloady.engines import music as music_engine
from downloady.engines.base import DownloadContext, EngineError, JobCancelledError, ProgressUpdate
from downloady.engines.music import DownloadedAudio, MusicEngine, resolve_url, ytdlp_download_audio
from downloady.models import (
    EntryMeta,
    ErrorCode,
    JobOptions,
    JobPhase,
    MediaKind,
    NewLibraryItem,
    Preset,
    Settings,
    TrackMeta,
)
from downloady.music.http import MusicCollection, fetch_bytes
from downloady.music.matcher import MatchResult
from downloady.organizer import claim_path

FFMPEG = shutil.which("ffmpeg")
JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00" + b"\x00" * 16 + b"\xff\xd9"


@pytest.fixture(scope="session")
def tone(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("audio") / "tone.opus"
    if FFMPEG is None:
        path.write_bytes(b"OggS-not-really")
        return path
    subprocess.run(
        [
            FFMPEG,
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "sine=duration=1",
            "-c:a",
            "libopus",
            str(path),
        ],
        check=True,
    )
    return path


def _track(**overrides: Any) -> TrackMeta:
    values: dict[str, Any] = {
        "title": "Paper Lanterns",
        "artists": ["Nova Fieldhouse", "The Quiet Orchard"],
        "album": "Harbour Lights",
        "album_artists": ["Nova Fieldhouse"],
        "track_number": 7,
        "track_total": 12,
        "release_date": "2021-09-03",
        "duration": 1.0,
        "cover_url": "https://covers.example/original.jpg",
        "source": "deezer",
        "source_id": "900000001",
        "source_url": "https://www.deezer.com/track/900000001",
    }
    values.update(overrides)
    return TrackMeta(**values)


MATCH = MatchResult(
    video_id="vid00000001",
    url="https://music.youtube.com/watch?v=vid00000001",
    title="Paper Lanterns",
    artists=("Nova Fieldhouse",),
    album="Matched Album",
    duration=1.0,
    thumbnail="https://lh3.googleusercontent.com/x=w1200-h1200",
    score=98.0,
)


class FakeDownloader:
    def __init__(self, source: Path, fail: BaseException | None = None) -> None:
        self.source = source
        self.fail = fail
        self.calls: list[tuple[str, Path, bool]] = []

    def __call__(
        self, url: str, base: Path, ctx: DownloadContext, *, to_mp3: bool
    ) -> DownloadedAudio:
        self.calls.append((url, base, to_mp3))
        partial = Path(f"{base}.webm.part")
        partial.write_bytes(b"partial")
        if self.fail is not None:
            raise self.fail
        partial.unlink()
        target = Path(f"{base}{self.source.suffix}")
        shutil.copyfile(self.source, target)
        return DownloadedAudio(path=target, acodec="opus")


class Harness:
    def __init__(self, tmp_path: Path, tone: Path, **settings: Any) -> None:
        self.updates: list[ProgressUpdate] = []
        self.settings = Settings(download_dir=str(tmp_path / "lib"), **settings)
        self.thumbs = tmp_path / "thumbs"
        self.downloader = FakeDownloader(tone)
        self.resolved: list[str] = []
        self.matched: list[TrackMeta] = []
        self.lyrics_calls: list[str] = []
        self.cover_urls: list[str] = []
        self.covers: dict[str, bytes | Exception] = {"https://covers.example/original.jpg": JPEG}
        self.resolve_result: Any = _track()

    def engine(self) -> MusicEngine:
        def resolver(url: str) -> Any:
            self.resolved.append(url)
            return self.resolve_result

        def match(track: TrackMeta) -> MatchResult:
            self.matched.append(track)
            return MATCH

        def lyrics(video_id: str) -> str | None:
            self.lyrics_calls.append(video_id)
            return "La la la"

        def cover(url: str) -> bytes:
            self.cover_urls.append(url)
            data = self.covers.get(url, EngineError(ErrorCode.UNAVAILABLE, "404"))
            if isinstance(data, Exception):
                raise data
            return data

        return MusicEngine(
            resolver=resolver,
            match=match,
            downloader=self.downloader,
            lyrics=lyrics,
            cover_fetcher=cover,
        )

    def ctx(
        self, *, entry: EntryMeta | None = None, preset: Preset = Preset.AUTO
    ) -> DownloadContext:
        return DownloadContext(
            job_id="job-123",
            url="https://www.deezer.com/track/900000001",
            preset=preset,
            options=JobOptions(),
            settings=self.settings,
            thumbs_dir=self.thumbs,
            report=self.updates.append,
            cancel_event=threading.Event(),
            entry=entry,
            playlist_title="Road Trip",
        )


@pytest.fixture
def harness(tmp_path: Path, tone: Path) -> Harness:
    return Harness(tmp_path, tone)


# --------------------------------------------------------------------------- inspect


def test_inspect_single_track(harness: Harness) -> None:
    result = harness.engine().inspect("https://www.deezer.com/track/900000001", harness.settings)

    assert result.engine == "music"
    assert result.kind == MediaKind.MUSIC
    assert (result.platform, result.platform_name) == ("deezer", "Deezer")
    assert result.media_id == "900000001"
    assert result.title == "Paper Lanterns"
    assert result.uploader == "Nova Fieldhouse, The Quiet Orchard"
    assert result.thumbnail == "https://covers.example/original.jpg"
    assert result.duration == 1.0
    assert result.track == _track()
    assert result.suggested_preset == Preset.AUDIO_BEST
    assert result.is_collection is False


def test_inspect_collection_lists_entries_with_tracks(harness: Harness) -> None:
    tracks = (
        _track(),
        _track(
            title="Signal Fires",
            source_id="900000002",
            source_url="https://www.deezer.com/track/900000002",
        ),
    )
    harness.resolve_result = MusicCollection(
        source="spotify",
        source_id="F" * 22,
        source_url="https://open.spotify.com/playlist/" + "F" * 22,
        collection_type="playlist",
        title="Rainy Commute",
        tracks=tracks,
        owner="someone",
        cover_url="https://mosaic.example/640",
        truncated=True,
        warnings=("truncated_100",),
    )

    result = harness.engine().inspect(
        "https://open.spotify.com/playlist/" + "F" * 22, harness.settings
    )

    assert result.is_collection is True
    assert result.collection_type == "playlist"
    assert (result.title, result.uploader, result.thumbnail) == (
        "Rainy Commute",
        "someone",
        "https://mosaic.example/640",
    )
    assert result.entry_count == 2
    assert result.truncated is True
    assert result.warnings == ["truncated_100"]
    entry = result.entries[1]
    assert entry.url == "https://www.deezer.com/track/900000002"
    assert entry.media_id == "900000002"
    assert entry.title == "Signal Fires"
    assert entry.artist == "Nova Fieldhouse, The Quiet Orchard"
    assert entry.track == tracks[1]


def test_inspect_empty_collection_is_unavailable(harness: Harness) -> None:
    harness.resolve_result = MusicCollection(
        source="deezer",
        source_id="1",
        source_url="https://www.deezer.com/playlist/1",
        collection_type="playlist",
        title="Empty",
        tracks=(),
    )

    with pytest.raises(EngineError) as info:
        harness.engine().inspect("https://www.deezer.com/playlist/1", harness.settings)

    assert info.value.code == ErrorCode.UNAVAILABLE


# --------------------------------------------------------------------------- download


def test_download_pre_resolved_entry_matches_downloads_tags_and_organises(harness: Harness) -> None:
    track = _track()
    entry = EntryMeta(url=track.source_url, media_id=track.source_id, track=track)

    items = harness.engine().download(harness.ctx(entry=entry))

    assert harness.resolved == []  # no re-fetch
    assert harness.matched == [track]
    item = items[0]
    expected = (
        Path(harness.settings.download_dir).resolve()
        / "Music/Nova Fieldhouse/Harbour Lights/07 - Paper Lanterns.opus"
    )
    assert Path(item.file_path) == expected and expected.is_file()
    assert item.kind == MediaKind.MUSIC
    assert (item.title, item.artist, item.album, item.album_artist) == (
        "Paper Lanterns",
        "Nova Fieldhouse, The Quiet Orchard",
        "Harbour Lights",
        "Nova Fieldhouse",
    )
    assert (item.track_number, item.release_year, item.platform) == (7, 2021, "deezer")
    assert (item.source_url, item.media_id, item.matched_url) == (
        "https://www.deezer.com/track/900000001",
        "900000001",
        MATCH.url,
    )
    assert item.acodec == "opus"
    assert item.thumbnail_path == str(harness.thumbs / "job-123.jpg")
    assert Path(item.thumbnail_path).read_bytes() == JPEG
    phases = [u.phase for u in harness.updates if u.phase]
    assert phases == [JobPhase.MATCHING, JobPhase.DOWNLOADING, JobPhase.PROCESSING]
    assert any(u.matched_url == MATCH.url for u in harness.updates)
    assert sorted(p.name for p in expected.parent.iterdir()) == [expected.name]  # no temp files
    assert harness.lyrics_calls == ["vid00000001"]
    assert harness.downloader.calls[0][0] == MATCH.url
    assert harness.downloader.calls[0][2] is False


@pytest.mark.skipif(FFMPEG is None, reason="ffmpeg is not installed")
def test_downloaded_file_carries_the_service_tags_and_cover(harness: Harness) -> None:
    item = harness.engine().download(harness.ctx(entry=EntryMeta(url="u", track=_track())))[0]

    tags = OggOpus(item.file_path).tags
    assert tags is not None
    assert tags["artist"] == ["Nova Fieldhouse", "The Quiet Orchard"]
    assert tags["album"] == ["Harbour Lights"]
    assert tags["lyrics"] == ["La la la"]
    assert "metadata_block_picture" in tags
    assert item.duration == pytest.approx(1.0, abs=0.1)


def test_download_without_entry_resolves_and_uses_match_album(harness: Harness) -> None:
    harness.resolve_result = _track(
        album=None, album_artists=[], track_number=None, source="spotify"
    )

    item = harness.engine().download(harness.ctx())[0]

    assert harness.resolved == ["https://www.deezer.com/track/900000001"]
    assert item.album == "Matched Album"
    assert item.album_artist == "Nova Fieldhouse"
    assert Path(item.file_path).name == "Paper Lanterns.opus"
    assert Path(item.file_path).parent.name == "Matched Album"
    assert harness.updates[0].phase == JobPhase.RESOLVING


def test_download_never_overwrites_an_existing_file(harness: Harness) -> None:
    engine = harness.engine()
    entry = EntryMeta(url="u", track=_track())

    first = engine.download(harness.ctx(entry=entry))[0]
    second = engine.download(harness.ctx(entry=entry))[0]

    assert Path(first.file_path).name == "07 - Paper Lanterns.opus"
    assert Path(second.file_path).name == "07 - Paper Lanterns (2).opus"
    assert Path(first.file_path).is_file() and Path(second.file_path).is_file()


def test_download_skips_a_name_another_job_has_claimed(harness: Harness) -> None:
    # Arrange: another running job (a different song with the same artist and title,
    # e.g. both in "Singles") already holds the final name.
    entry = EntryMeta(url="u", track=_track())
    taken = (
        Path(harness.settings.download_dir).resolve()
        / "Music/Nova Fieldhouse/Harbour Lights/07 - Paper Lanterns.opus"
    )
    claim_path("other-job", taken)

    # Act
    item = harness.engine().download(harness.ctx(entry=entry))[0]

    # Assert
    assert Path(item.file_path).name == "07 - Paper Lanterns (2).opus"


def test_download_passes_a_dangling_symlink_at_the_final_name(harness: Harness) -> None:
    # Arrange: the old file was moved to a disk that is not mounted; its link stayed.
    entry = EntryMeta(url="u", track=_track())
    folder = Path(harness.settings.download_dir).resolve() / "Music/Nova Fieldhouse/Harbour Lights"
    folder.mkdir(parents=True)
    link = folder / "07 - Paper Lanterns.opus"
    link.symlink_to(folder / "unmounted" / "07 - Paper Lanterns.opus")
    items: list[NewLibraryItem] = []
    worker = threading.Thread(
        target=lambda: items.extend(harness.engine().download(harness.ctx(entry=entry))),
        daemon=True,
    )

    # Act
    worker.start()
    worker.join(10)

    # Assert
    assert not worker.is_alive(), "download never finished (endless loop)"
    assert Path(items[0].file_path).name == "07 - Paper Lanterns (2).opus"
    assert link.is_symlink()
    assert sorted(p.name for p in folder.iterdir()) == sorted(
        [link.name, "07 - Paper Lanterns (2).opus"]
    )


@pytest.mark.parametrize(
    ("preset", "music_format", "to_mp3"),
    [
        (Preset.AUTO, "original", False),
        (Preset.AUDIO_BEST, "original", False),
        (Preset.AUDIO_MP3, "original", True),
        (Preset.AUTO, "mp3", True),
    ],
)
def test_mp3_is_requested_by_preset_or_setting(
    tmp_path: Path, tone: Path, preset: Preset, music_format: str, to_mp3: bool
) -> None:
    harness = Harness(tmp_path, tone, music_format=music_format)

    harness.engine().download(harness.ctx(entry=EntryMeta(url="u", track=_track()), preset=preset))

    assert harness.downloader.calls[0][2] is to_mp3


def test_lyrics_are_skipped_when_disabled(tmp_path: Path, tone: Path) -> None:
    harness = Harness(tmp_path, tone, lyrics=False)

    harness.engine().download(harness.ctx(entry=EntryMeta(url="u", track=_track())))

    assert harness.lyrics_calls == []


def test_cover_falls_back_to_the_match_thumbnail(harness: Harness) -> None:
    harness.covers = {
        "https://covers.example/original.jpg": b"<html>not an image</html>",
        MATCH.thumbnail or "": JPEG,
    }

    item = harness.engine().download(harness.ctx(entry=EntryMeta(url="u", track=_track())))[0]

    assert harness.cover_urls == ["https://covers.example/original.jpg", MATCH.thumbnail]
    assert item.thumbnail_path is not None


def test_spotify_original_cover_falls_back_to_the_640_variant(harness: Harness) -> None:
    original = "https://i.scdn.co/image/ab67616d000082c1abc"
    harness.covers = {
        original: EngineError(ErrorCode.UNAVAILABLE, "404"),
        "https://i.scdn.co/image/ab67616d0000b273abc": JPEG,
    }
    track = _track(cover_url=original)

    item = harness.engine().download(harness.ctx(entry=EntryMeta(url="u", track=track)))[0]

    assert harness.cover_urls == [original, "https://i.scdn.co/image/ab67616d0000b273abc"]
    assert item.thumbnail_path is not None


def test_no_cover_anywhere_still_downloads(harness: Harness) -> None:
    harness.covers = {}

    item = harness.engine().download(harness.ctx(entry=EntryMeta(url="u", track=_track())))[0]

    assert item.thumbnail_path is None
    assert Path(item.file_path).is_file()


def test_cancel_before_start_raises(harness: Harness) -> None:
    ctx = harness.ctx(entry=EntryMeta(url="u", track=_track()))
    ctx.cancel_event.set()

    with pytest.raises(JobCancelledError):
        harness.engine().download(ctx)

    assert harness.matched == []


def test_failed_download_cleans_up_temp_files(harness: Harness) -> None:
    harness.downloader.fail = JobCancelledError()

    with pytest.raises(JobCancelledError):
        harness.engine().download(harness.ctx(entry=EntryMeta(url="u", track=_track())))

    folder = Path(harness.settings.download_dir).resolve() / "Music/Nova Fieldhouse/Harbour Lights"
    assert list(folder.iterdir()) == []


def test_collection_url_cannot_be_downloaded_as_one_item(harness: Harness) -> None:
    harness.resolve_result = MusicCollection(
        source="deezer",
        source_id="1",
        source_url="https://www.deezer.com/album/1",
        collection_type="album",
        title="A",
        tracks=(_track(),),
    )

    with pytest.raises(EngineError) as info:
        harness.engine().download(harness.ctx())

    assert info.value.code == ErrorCode.UNSUPPORTED_URL


def test_duration_mismatch_is_logged(harness: Harness, caplog: pytest.LogCaptureFixture) -> None:
    if FFMPEG is None:
        pytest.skip("needs a real audio file")
    track = _track(duration=300.0)

    with caplog.at_level(logging.WARNING, logger="downloady.music"):
        harness.engine().download(harness.ctx(entry=EntryMeta(url="u", track=track)))

    assert "Duration mismatch" in caplog.text


# --------------------------------------------------------------------------- dispatch


def test_resolve_url_dispatches_by_platform(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[tuple[str, str]] = []
    for key in ("spotify", "deezer", "apple_music"):
        monkeypatch.setitem(
            music_engine._RESOLVERS, key, lambda url, key=key: seen.append((key, url)) or _track()
        )

    resolve_url("spotify:track:" + "A" * 22)
    resolve_url("https://www.deezer.com/track/1")
    resolve_url("https://music.apple.com/us/song/x/1")

    assert [key for key, _ in seen] == ["spotify", "deezer", "apple_music"]
    with pytest.raises(EngineError) as info:
        resolve_url("https://example.com/song")
    assert info.value.code == ErrorCode.UNSUPPORTED_URL


# --------------------------------------------------------------------------- yt-dlp downloader


class FakeYoutubeDL:
    params: ClassVar[dict[str, Any]] = {}
    info: ClassVar[dict[str, Any]] = {}
    error: ClassVar[Exception | None] = None

    def __init__(self, params: dict[str, Any]) -> None:
        FakeYoutubeDL.params = params

    def __enter__(self) -> FakeYoutubeDL:
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def extract_info(self, url: str, download: bool = True) -> dict[str, Any]:
        if FakeYoutubeDL.error is not None:
            raise FakeYoutubeDL.error
        return FakeYoutubeDL.info


@pytest.fixture
def fake_ytdlp(monkeypatch: pytest.MonkeyPatch) -> type[FakeYoutubeDL]:
    monkeypatch.setattr(music_engine, "ReadOnlyCookiesYoutubeDL", FakeYoutubeDL)
    FakeYoutubeDL.error = None
    FakeYoutubeDL.info = {}
    return FakeYoutubeDL


@pytest.mark.parametrize(("to_mp3", "codec"), [(False, "best"), (True, "mp3")])
def test_ytdlp_downloader_requests_best_audio_without_reencoding(
    tmp_path: Path, harness: Harness, fake_ytdlp: type[FakeYoutubeDL], to_mp3: bool, codec: str
) -> None:
    base = tmp_path / "100% Folder" / ".downloady-job"
    base.parent.mkdir()
    out = Path(f"{base}.opus")
    out.write_bytes(b"x")
    fake_ytdlp.info = {"requested_downloads": [{"filepath": str(out)}], "acodec": "opus"}

    audio = ytdlp_download_audio(MATCH.url, base, harness.ctx(), to_mp3=to_mp3)

    params = fake_ytdlp.params
    assert params["format"] == "ba/b"
    assert params["outtmpl"]["default"] == str(base).replace("%", "%%") + ".%(ext)s"
    assert params["postprocessors"][0]["key"] == "FFmpegExtractAudio"
    assert params["postprocessors"][0]["preferredcodec"] == codec
    assert params["postprocessors"][0].get("preferredquality") == ("320" if to_mp3 else None)
    assert params["overwrites"] is False and params["noplaylist"] is True
    assert len(params["progress_hooks"]) == 1 and len(params["postprocessor_hooks"]) == 1
    assert audio == DownloadedAudio(path=out, acodec="opus")


def test_ytdlp_downloader_maps_errors(
    tmp_path: Path, harness: Harness, fake_ytdlp: type[FakeYoutubeDL]
) -> None:
    fake_ytdlp.error = RuntimeError("ERROR: [youtube] x: Sign in to confirm you're not a bot")

    with pytest.raises(EngineError) as info:
        ytdlp_download_audio(MATCH.url, tmp_path / "base", harness.ctx(), to_mp3=False)

    assert info.value.code == ErrorCode.BOT_CHECK


def test_ytdlp_downloader_without_a_reported_file_fails(
    tmp_path: Path, harness: Harness, fake_ytdlp: type[FakeYoutubeDL]
) -> None:
    fake_ytdlp.info = {"requested_downloads": [{"filepath": str(tmp_path / "missing.opus")}]}

    with pytest.raises(EngineError) as info:
        ytdlp_download_audio(MATCH.url, tmp_path / "base", harness.ctx(), to_mp3=False)

    assert info.value.code == ErrorCode.UNKNOWN


@pytest.mark.network
def test_network_spotify_track_inspect_and_match() -> None:
    # Kevin MacLeod (incompetech.com, CC BY) - "Sneaky Snitch". The YouTube download itself is
    # not exercised here (it depends on the network/IP), only resolve + inspect + match.
    engine = MusicEngine()
    settings = Settings(download_dir="/tmp/unused")

    result = engine.inspect("https://open.spotify.com/track/4Y8zeYUPDn22jIsYJId8KI", settings)

    assert result.track is not None
    assert result.track.artists == ["Kevin MacLeod"]


# --------------------------------------------------------------------------- cover fetching


@respx.mock
def test_fetch_bytes_returns_small_files_and_enforces_the_size_cap() -> None:
    respx.get("https://covers.example/a.jpg").respond(200, content=JPEG)
    respx.get("https://covers.example/big.jpg").respond(200, content=b"x" * 2048)
    respx.get("https://covers.example/gone.jpg").respond(404)
    respx.get("https://covers.example/down.jpg").mock(side_effect=httpx.ConnectError("down"))

    assert fetch_bytes("https://covers.example/a.jpg") == JPEG
    with pytest.raises(EngineError) as too_big:
        fetch_bytes("https://covers.example/big.jpg", max_bytes=1024)
    with pytest.raises(EngineError) as gone:
        fetch_bytes("https://covers.example/gone.jpg")
    with pytest.raises(EngineError) as down:
        fetch_bytes("https://covers.example/down.jpg")

    assert too_big.value.code == ErrorCode.UNKNOWN
    assert gone.value.code == ErrorCode.UNAVAILABLE
    assert down.value.code == ErrorCode.NETWORK
