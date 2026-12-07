"""Where files go: safe names, folder templates, playlists.

Every path Downloady writes is built here and checked to stay inside the library root.
For ``video``/``music``/``audio`` the target is a file path WITHOUT extension; for
``image``/``file`` it is a directory (gallery-dl and direct downloads pick file names).
"""

from __future__ import annotations

import os
import re
import unicodedata
from collections.abc import Mapping, Sequence
from pathlib import Path

from downloady.engines.base import EngineError
from downloady.models import ErrorCode, MediaKind, Settings

_FORBIDDEN = {
    "/": "-",
    "\\": "-",
    ":": " -",
    "*": "",
    "?": "",
    '"': "'",
    "<": "(",
    ">": ")",
    "|": "-",
}
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_SPACES = re.compile(r"\s+")
_RESERVED = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}
_MAX_BYTES = 240

_FALLBACKS: dict[str, str] = {
    "title": "Untitled",
    "id": "noid",
    "platform": "web",
    "uploader": "Unknown",
    "artist": "Unknown Artist",
    "album": "Singles",
    "year": "Unknown",
    "playlist": "Playlist",
}


def sanitize_component(value: str, *, max_len: int = 150) -> str:
    """Make ``value`` safe as ONE path component on Windows, macOS and Linux."""
    text = unicodedata.normalize("NFC", str(value))
    text = _CONTROL.sub(" ", text)
    for bad, good in _FORBIDDEN.items():
        text = text.replace(bad, good)
    text = _SPACES.sub(" ", text).strip()
    text = text.rstrip(". ").strip()
    if not text or set(text) <= {"."}:
        return "_"
    stem, dot, ext = text.partition(".")
    if stem.upper() in _RESERVED:
        text = f"{stem}_{dot}{ext}"
    if len(text) > max_len:
        text = text[:max_len].rstrip(". ")
    while len(text.encode("utf-8")) > _MAX_BYTES:
        text = text[:-1]
    text = text.rstrip(". ").strip()
    return text or "_"


def _field_values(fields: Mapping[str, object]) -> dict[str, str]:
    def text(key: str) -> str | None:
        raw = fields.get(key)
        if raw is None:
            return None
        value = str(raw).strip()
        return value or None

    values = {key: text(key) or fallback for key, fallback in _FALLBACKS.items()}
    values["album_artist"] = text("album_artist") or text("artist") or _FALLBACKS["artist"]
    track = fields.get("track_number")
    values["track_prefix"] = f"{int(str(track)):02d} - " if _is_int(track) else ""
    return {
        key: sanitize_component(val) if key != "track_prefix" else val
        for key, val in values.items()
    }


def _is_int(value: object) -> bool:
    try:
        return value is not None and int(str(value)) > 0
    except ValueError:
        return False


def render_template(template: str, fields: Mapping[str, object]) -> Path:
    """Render a validated template into a RELATIVE path with sanitised segments."""
    values = _field_values(fields)
    segments = [seg for seg in re.split(r"[\\/]", template) if seg.strip()]
    rendered = [sanitize_component(seg.format_map(values)) for seg in segments]
    return Path(*rendered) if rendered else Path("_")


def _root(settings: Settings) -> Path:
    return Path(settings.download_dir).expanduser().resolve()


def build_target(settings: Settings, kind: MediaKind, fields: Mapping[str, object]) -> Path:
    """Absolute target inside the library root (see module docstring)."""
    root = _root(settings)
    template = getattr(settings.templates, kind.value)
    target = (root / render_template(template, fields)).resolve()
    if not target.is_relative_to(root):
        raise EngineError(ErrorCode.DISK, "Refusing to write outside the download folder")
    return target


def unique_path(path: Path) -> Path:
    """``name.ext`` -> ``name (2).ext`` -> ``name (3).ext`` ... until it does not exist."""
    if not path.exists():
        return path
    suffix = "".join(path.suffixes[-1:])
    stem = path.name[: len(path.name) - len(suffix)] if suffix else path.name
    counter = 2
    while True:
        candidate = path.with_name(f"{stem} ({counter}){suffix}")
        if not candidate.exists():
            return candidate
        counter += 1


def write_playlist_m3u(settings: Settings, title: str, files: Sequence[str]) -> str | None:
    """Write ``<root>/Playlists/<title>.m3u8`` (paths relative to it). Returns its path."""
    existing = [Path(f) for f in files if f and Path(f).exists()]
    if not existing:
        return None
    root = _root(settings)
    folder = root / "Playlists"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{sanitize_component(title or 'Playlist')}.m3u8"
    lines = ["#EXTM3U"]
    for file in existing:
        rel = os.path.relpath(file.resolve(), folder)
        lines.append(rel.replace(os.sep, "/"))
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return str(target)


def prune_empty_dirs(start: Path, root: Path) -> None:
    """Remove ``start`` and its parents while they are empty, stopping at ``root``.

    Only folders strictly inside ``root`` are touched, so the download folder itself and
    anything outside it are never removed. A folder that is not empty ends the walk."""
    root = root.resolve()
    current = start.resolve()
    while current != root and current.is_relative_to(root):
        try:
            current.rmdir()  # fails unless the folder is empty
        except OSError:
            return
        current = current.parent
