from __future__ import annotations

import base64
import shutil
import struct
import subprocess
import zlib
from pathlib import Path
from typing import Any

import mutagen
import pytest
from mutagen.flac import FLAC, Picture
from mutagen.id3 import ID3
from mutagen.mp4 import MP4, MP4Cover

from downloady.models import TrackMeta
from downloady.music import tagger

FFMPEG = shutil.which("ffmpeg")
pytestmark = pytest.mark.skipif(FFMPEG is None, reason="ffmpeg is not installed")

ENCODERS = {
    ".opus": ["-c:a", "libopus", "-b:a", "32k"],
    ".ogg": ["-c:a", "vorbis", "-strict", "experimental", "-ac", "2"],
    ".m4a": ["-c:a", "aac", "-b:a", "32k"],
    ".mp3": ["-c:a", "libmp3lame", "-b:a", "32k"],
    ".flac": ["-c:a", "flac"],
}


def _audio(tmp_path: Path, suffix: str, seconds: float = 1.0) -> Path:
    path = tmp_path / f"tone{suffix}"
    command = [
        str(FFMPEG),
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        f"sine=frequency=440:duration={seconds}",
        *ENCODERS[suffix],
        "-y",
        str(path),
    ]
    result = subprocess.run(command, capture_output=True, check=False)
    if result.returncode != 0:
        pytest.skip(f"ffmpeg cannot encode {suffix}: {result.stderr.decode(errors='replace')}")
    return path


def _png() -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    header = struct.pack(">IIBBBBB", 2, 2, 8, 2, 0, 0, 0)
    pixels = zlib.compress(b"\x00\xff\x00\x00\xff\x00\x00" * 2)
    return (
        b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", pixels) + chunk(b"IEND", b"")
    )


JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00" + b"\x00" * 32 + b"\xff\xd9"


def _track(**overrides: Any) -> TrackMeta:
    values: dict[str, Any] = {
        "title": "Paper Lanterns",
        "artists": ["Nova Fieldhouse", "The Quiet Orchard"],
        "album": "Harbour Lights",
        "album_artists": ["Nova Fieldhouse"],
        "track_number": 7,
        "track_total": 12,
        "disc_number": 2,
        "release_date": "2021-09-03",
        "duration": 1.0,
        "isrc": "ZZAA12100007",
        "explicit": True,
        "source": "spotify",
        "source_id": "A" * 22,
        "source_url": "https://open.spotify.com/track/" + "A" * 22,
    }
    values.update(overrides)
    return TrackMeta(**values)


@pytest.mark.parametrize("suffix", [".opus", ".ogg"])
def test_ogg_round_trip_with_vorbis_comments_and_picture_block(tmp_path: Path, suffix: str) -> None:
    path = _audio(tmp_path, suffix)

    tagger.tag_file(path, _track(), JPEG, "Line one\nLine two")

    tags = mutagen.File(path).tags
    assert tags["title"] == ["Paper Lanterns"]
    assert tags["artist"] == ["Nova Fieldhouse", "The Quiet Orchard"]
    assert tags["albumartist"] == ["Nova Fieldhouse"]
    assert tags["album"] == ["Harbour Lights"]
    assert (tags["tracknumber"], tags["tracktotal"], tags["discnumber"]) == (["7"], ["12"], ["2"])
    assert tags["date"] == ["2021-09-03"]
    assert tags["isrc"] == ["ZZAA12100007"]
    assert tags["lyrics"] == ["Line one\nLine two"]
    picture = Picture(base64.b64decode(tags["metadata_block_picture"][0]))
    assert (picture.type, picture.mime, picture.data) == (3, "image/jpeg", JPEG)


def test_flac_round_trip_with_embedded_png_cover(tmp_path: Path) -> None:
    path = _audio(tmp_path, ".flac")
    png = _png()

    tagger.tag_file(path, _track(), png, None)

    audio = FLAC(path)
    assert audio["artist"] == ["Nova Fieldhouse", "The Quiet Orchard"]
    assert audio["title"] == ["Paper Lanterns"]
    assert "lyrics" not in audio
    assert [(p.mime, p.type, p.data) for p in audio.pictures] == [("image/png", 3, png)]


def test_m4a_round_trip_with_itunes_atoms(tmp_path: Path) -> None:
    path = _audio(tmp_path, ".m4a")

    tagger.tag_file(path, _track(), JPEG, "Lyric text")

    tags = MP4(path).tags
    assert tags is not None
    assert tags["\xa9nam"] == ["Paper Lanterns"]
    assert tags["\xa9ART"] == ["Nova Fieldhouse", "The Quiet Orchard"]
    assert tags["aART"] == ["Nova Fieldhouse"]
    assert tags["\xa9alb"] == ["Harbour Lights"]
    assert tags["trkn"] == [(7, 12)]
    assert tags["disk"] == [(2, 0)]
    assert tags["\xa9day"] == ["2021-09-03"]
    assert tags["\xa9lyr"] == ["Lyric text"]
    assert tags["rtng"] == [1]
    assert bytes(tags["----:com.apple.iTunes:ISRC"][0]) == b"ZZAA12100007"
    cover = tags["covr"][0]
    assert bytes(cover) == JPEG
    assert cover.imageformat == MP4Cover.FORMAT_JPEG


def test_mp3_round_trip_with_id3v24_frames(tmp_path: Path) -> None:
    path = _audio(tmp_path, ".mp3")

    tagger.tag_file(path, _track(), _png(), "Some lyrics")

    tags = ID3(path)
    assert tags.version == (2, 4, 0)
    assert tags["TIT2"].text == ["Paper Lanterns"]
    assert tags["TPE1"].text == ["Nova Fieldhouse", "The Quiet Orchard"]
    assert tags["TPE2"].text == ["Nova Fieldhouse"]
    assert tags["TALB"].text == ["Harbour Lights"]
    assert tags["TRCK"].text == ["7/12"]
    assert tags["TPOS"].text == ["2"]
    assert str(tags["TDRC"].text[0]) == "2021-09-03"
    assert tags["TSRC"].text == ["ZZAA12100007"]
    assert tags.getall("USLT")[0].text == "Some lyrics"
    apic = tags.getall("APIC")[0]
    assert (apic.mime, apic.type, apic.data) == ("image/png", 3, _png())


def test_mp3_without_any_id3_header_gets_tagged(tmp_path: Path) -> None:
    path = _audio(tmp_path, ".mp3")
    ID3(path).delete(path)

    tagger.tag_file(
        path, _track(album=None, album_artists=[]), None, None, album_fallback="From Match"
    )

    tags = ID3(path)
    assert tags["TALB"].text == ["From Match"]
    assert tags["TPE2"].text == ["Nova Fieldhouse"]  # first artist when no album artist
    assert tags.getall("APIC") == []


def test_minimal_track_writes_only_known_fields(tmp_path: Path) -> None:
    path = _audio(tmp_path, ".m4a")
    track = _track(
        album=None,
        album_artists=[],
        track_number=None,
        track_total=None,
        disc_number=None,
        release_date=None,
        isrc=None,
        explicit=False,
    )

    tagger.tag_file(path, track, None, None)

    tags = MP4(path).tags
    assert tags is not None
    assert "trkn" not in tags and "covr" not in tags and "rtng" not in tags


def test_non_jpeg_png_cover_is_not_embedded(tmp_path: Path) -> None:
    path = _audio(tmp_path, ".flac")

    tagger.tag_file(path, _track(), b"RIFF\x00\x00\x00\x00WEBPVP8 ", None)

    assert FLAC(path).pictures == []
    assert FLAC(path)["title"] == ["Paper Lanterns"]


def test_unknown_format_is_skipped_without_error(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    path = tmp_path / "song.wav"
    path.write_bytes(b"RIFF")

    tagger.tag_file(path, _track(), JPEG, None)

    assert path.read_bytes() == b"RIFF"
    assert "unsupported format" in caplog.text


def test_corrupt_file_is_logged_not_raised(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    path = tmp_path / "broken.m4a"
    path.write_bytes(b"not an mp4 file at all")

    tagger.tag_file(path, _track(), None, None)

    assert "Could not tag" in caplog.text


def test_read_duration(tmp_path: Path) -> None:
    path = _audio(tmp_path, ".opus", seconds=2.0)
    broken = tmp_path / "x.mp3"
    broken.write_bytes(b"")

    assert tagger.read_duration(path) == pytest.approx(2.0, abs=0.1)
    assert tagger.read_duration(broken) is None
    assert tagger.read_duration(tmp_path / "missing.opus") is None


@pytest.mark.parametrize(
    ("data", "mime"),
    [(JPEG, "image/jpeg"), (_png(), "image/png"), (b"GIF89a", None), (None, None), (b"", None)],
)
def test_sniff_image(data: bytes | None, mime: str | None) -> None:
    assert tagger.sniff_image(data) == mime
