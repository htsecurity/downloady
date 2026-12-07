"""Embed music-service metadata, cover art and lyrics into audio files (mutagen).

Formats: Opus/Ogg Vorbis (Vorbis comments + METADATA_BLOCK_PICTURE), FLAC, M4A/MP4
(iTunes atoms) and MP3 (ID3v2.4). Multiple artists are stored as multi-value tags.
Unknown formats are logged and skipped; a tagging failure never loses the audio file.
"""

from __future__ import annotations

import base64
import logging
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import mutagen.flac
import mutagen.id3
import mutagen.mp4
import mutagen.oggopus
import mutagen.oggvorbis
from mutagen import MutagenError

from downloady.models import TrackMeta

log = logging.getLogger("downloady.music.tagger")

# mutagen ships py.typed but most of its API is unannotated: keep the untyped surface here.
FLAC: Any = mutagen.flac.FLAC
Picture: Any = mutagen.flac.Picture
ID3: Any = mutagen.id3.ID3
ID3NoHeaderError: type[Exception] = mutagen.id3.ID3NoHeaderError
APIC: Any = mutagen.id3.APIC
TALB: Any = mutagen.id3.TALB
TDRC: Any = mutagen.id3.TDRC
TIT2: Any = mutagen.id3.TIT2
TPE1: Any = mutagen.id3.TPE1
TPE2: Any = mutagen.id3.TPE2
TPOS: Any = mutagen.id3.TPOS
TRCK: Any = mutagen.id3.TRCK
TSRC: Any = mutagen.id3.TSRC
TXXX: Any = mutagen.id3.TXXX
USLT: Any = mutagen.id3.USLT
MP4: Any = mutagen.mp4.MP4
MP4Cover: Any = mutagen.mp4.MP4Cover
MP4FreeForm: Any = mutagen.mp4.MP4FreeForm
OggOpus: Any = mutagen.oggopus.OggOpus
OggVorbis: Any = mutagen.oggvorbis.OggVorbis
open_audio: Any = mutagen.File

FRONT_COVER = 3  # ID3/FLAC picture type "Cover (front)"
MP4_EXPLICIT = 1


@dataclass(frozen=True)
class Cover:
    data: bytes
    mime: str  # "image/jpeg" | "image/png"


@dataclass(frozen=True)
class TagFields:
    title: str
    artists: tuple[str, ...]
    album: str | None
    album_artists: tuple[str, ...]
    track_number: int | None
    track_total: int | None
    disc_number: int | None
    date: str | None
    isrc: str | None
    explicit: bool


def sniff_image(data: bytes | None) -> str | None:
    """MIME type of JPEG/PNG bytes, else ``None`` (other formats are not embedded)."""
    if not data:
        return None
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    return None


def build_fields(track: TrackMeta, album_fallback: str | None = None) -> TagFields:
    album_artists = track.album_artists or [track.artists[0]]
    return TagFields(
        title=track.title,
        artists=tuple(track.artists),
        album=track.album or album_fallback,
        album_artists=tuple(album_artists),
        track_number=track.track_number,
        track_total=track.track_total,
        disc_number=track.disc_number,
        date=track.release_date,
        isrc=track.isrc,
        explicit=track.explicit,
    )


# --------------------------------------------------------------------------- vorbis / flac


def _vorbis_values(fields: TagFields, lyrics: str | None) -> dict[str, list[str]]:
    values: dict[str, list[str]] = {
        "TITLE": [fields.title],
        "ARTIST": list(fields.artists),
        "ARTISTS": list(fields.artists),
        "ALBUMARTIST": list(fields.album_artists),
    }
    optional = {
        "ALBUM": fields.album,
        "TRACKNUMBER": fields.track_number,
        "TRACKTOTAL": fields.track_total,
        "DISCNUMBER": fields.disc_number,
        "DATE": fields.date,
        "ISRC": fields.isrc,
        "LYRICS": lyrics,
        "ITUNESADVISORY": "1" if fields.explicit else None,
    }
    values.update({key: [str(value)] for key, value in optional.items() if value})
    return values


def _picture(cover: Cover) -> Any:
    picture = Picture()
    picture.type = FRONT_COVER
    picture.mime = cover.mime
    picture.desc = "Cover"
    picture.data = cover.data
    return picture


def _tag_ogg(path: Path, fields: TagFields, cover: Cover | None, lyrics: str | None) -> None:
    try:
        audio = OggOpus(path)
    except MutagenError:
        audio = OggVorbis(path)
    if audio.tags is None:
        audio.add_tags()
    tags = audio.tags
    assert tags is not None
    for key, value in _vorbis_values(fields, lyrics).items():
        tags[key] = value
    if cover:
        encoded = base64.b64encode(_picture(cover).write()).decode("ascii")
        tags["METADATA_BLOCK_PICTURE"] = [encoded]
    audio.save()


def _tag_flac(path: Path, fields: TagFields, cover: Cover | None, lyrics: str | None) -> None:
    audio = FLAC(path)
    if audio.tags is None:
        audio.add_tags()
    tags = audio.tags
    assert tags is not None
    for key, value in _vorbis_values(fields, lyrics).items():
        tags[key] = value
    if cover:
        audio.clear_pictures()
        audio.add_picture(_picture(cover))
    audio.save()


# --------------------------------------------------------------------------- mp4


def _tag_mp4(path: Path, fields: TagFields, cover: Cover | None, lyrics: str | None) -> None:
    audio = MP4(path)
    if audio.tags is None:
        audio.add_tags()
    tags = audio.tags
    assert tags is not None
    tags["\xa9nam"] = [fields.title]
    tags["\xa9ART"] = list(fields.artists)
    tags["aART"] = list(fields.album_artists)
    if fields.album:
        tags["\xa9alb"] = [fields.album]
    if fields.track_number:
        tags["trkn"] = [(fields.track_number, fields.track_total or 0)]
    if fields.disc_number:
        tags["disk"] = [(fields.disc_number, 0)]
    if fields.date:
        tags["\xa9day"] = [fields.date]
    if lyrics:
        tags["\xa9lyr"] = [lyrics]
    if fields.isrc:
        tags["----:com.apple.iTunes:ISRC"] = [MP4FreeForm(fields.isrc.encode("utf-8"))]
    if fields.explicit:
        tags["rtng"] = [MP4_EXPLICIT]
    if cover:
        kind = MP4Cover.FORMAT_PNG if cover.mime == "image/png" else MP4Cover.FORMAT_JPEG
        tags["covr"] = [MP4Cover(cover.data, imageformat=kind)]
    audio.save()


# --------------------------------------------------------------------------- mp3


def _number(value: int | None, total: int | None) -> str | None:
    if not value:
        return None
    return f"{value}/{total}" if total else str(value)


def _tag_mp3(path: Path, fields: TagFields, cover: Cover | None, lyrics: str | None) -> None:
    try:
        tags = ID3(path)
    except ID3NoHeaderError:
        tags = ID3()
    utf8 = 3
    tags.setall("TIT2", [TIT2(encoding=utf8, text=[fields.title])])
    tags.setall("TPE1", [TPE1(encoding=utf8, text=list(fields.artists))])
    tags.setall("TPE2", [TPE2(encoding=utf8, text=list(fields.album_artists))])
    optional = (
        ("TALB", TALB, fields.album),
        ("TRCK", TRCK, _number(fields.track_number, fields.track_total)),
        ("TPOS", TPOS, _number(fields.disc_number, None)),
        ("TDRC", TDRC, fields.date),
        ("TSRC", TSRC, fields.isrc),
    )
    for frame_id, frame, value in optional:
        if value:
            tags.setall(frame_id, [frame(encoding=utf8, text=[value])])
    if fields.explicit:
        tags.add(TXXX(encoding=utf8, desc="ITUNESADVISORY", text=["1"]))
    if lyrics:
        tags.setall("USLT", [USLT(encoding=utf8, lang="eng", desc="", text=lyrics)])
    if cover:
        apic = APIC(encoding=utf8, mime=cover.mime, type=FRONT_COVER, desc="Cover", data=cover.data)
        tags.setall("APIC", [apic])
    tags.save(path, v2_version=4)


# --------------------------------------------------------------------------- entry point

Writer = Callable[[Path, TagFields, "Cover | None", "str | None"], None]
_WRITERS: dict[str, Writer] = {
    ".opus": _tag_ogg,
    ".ogg": _tag_ogg,
    ".oga": _tag_ogg,
    ".flac": _tag_flac,
    ".m4a": _tag_mp4,
    ".mp4": _tag_mp4,
    ".m4b": _tag_mp4,
    ".mp3": _tag_mp3,
}


def supported(path: Path) -> bool:
    return path.suffix.lower() in _WRITERS


def tag_file(
    path: Path,
    track: TrackMeta,
    cover: bytes | None,
    lyrics: str | None,
    *,
    album_fallback: str | None = None,
) -> None:
    """Write tags + front cover + lyrics into ``path`` (failures are logged, never raised)."""
    writer = _WRITERS.get(path.suffix.lower())
    if writer is None:
        log.warning("Not tagging %s: unsupported format %r", path.name, path.suffix)
        return
    mime = sniff_image(cover)
    if cover and mime is None:
        log.info("Cover for %s is not JPEG/PNG: not embedded", path.name)
    picture = Cover(cover, mime) if cover and mime else None
    try:
        writer(path, build_fields(track, album_fallback), picture, lyrics or None)
    except (MutagenError, OSError, ValueError) as exc:
        log.warning("Could not tag %s: %s", path.name, exc)


def read_duration(path: Path) -> float | None:
    """Real duration of an audio file in seconds (``None`` if unreadable)."""
    try:
        audio = open_audio(path)
    except (MutagenError, OSError) as exc:
        log.info("Could not read the duration of %s: %s", path.name, exc)
        return None
    length = getattr(getattr(audio, "info", None), "length", None)
    if isinstance(length, int | float) and length > 0:
        return round(float(length), 3)
    return None
