"""Where files go: safe names, folder templates, playlists.

Every path Downloady writes is built here and checked to stay inside the library root.
For ``video``/``music``/``audio`` the target is a file path WITHOUT extension; for
``image``/``file`` it is a directory (gallery-dl and direct downloads pick file names).

Jobs run in parallel, so a free name is not enough: every engine takes its final name
through :func:`claim_path`, which also skips names another running job holds. Claims
belong to a job id and are released by the job manager when the job ends.
"""

from __future__ import annotations

import os
import re
import threading
import unicodedata
from collections.abc import Callable, Iterator, Mapping, Sequence
from itertools import islice
from pathlib import Path

from downloady.engines.base import EngineError
from downloady.models import ErrorCode, MediaKind, Settings
from downloady.safety import sensitive_reason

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
    text = text.strip(". ")  # no hidden files/folders, no trailing dot (Windows)
    if not text:
        return "_"
    stem, dot, ext = text.partition(".")
    if stem.upper() in _RESERVED:
        text = f"{stem}_{dot}{ext}"
    if len(text) > max_len:
        text = text[:max_len].rstrip(". ")
    while len(text.encode("utf-8")) > _MAX_BYTES:
        text = text[:-1]
    text = text.strip(". ")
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
    """Absolute target inside the library root (see module docstring). Refuses targets
    that resolve (through links) outside the root, into a hidden folder or into the
    app's or Python's own folders (:func:`downloady.safety.sensitive_reason`)."""
    root = _root(settings)
    template = getattr(settings.templates, kind.value)
    target = (root / render_template(template, fields)).resolve()
    if not target.is_relative_to(root):
        raise EngineError(ErrorCode.DISK, "Refusing to write outside the download folder")
    reason = sensitive_reason(target)
    if reason:
        raise EngineError(ErrorCode.DISK, f"Refusing to write there: {reason}")
    return target


def unique_path(path: Path) -> Path:
    """``name.ext`` -> ``name (2).ext`` -> ``name (3).ext`` ... until it does not exist."""
    return next(c for c in _numbered(path, stem=False) if not os.path.lexists(c))


def _numbered(path: Path, *, stem: bool) -> Iterator[Path]:
    """``path``, then ``name (2).ext``... (``stem``: no extension, ``name (2)``...)."""
    yield path
    suffix = "" if stem else "".join(path.suffixes[-1:])
    base = path.name[: len(path.name) - len(suffix)] if suffix else path.name
    counter = 2
    while True:
        yield path.with_name(f"{base} ({counter}){suffix}")
        counter += 1


# --------------------------------------------------------------------------- claims

MAX_CANDIDATES = 10_000  # "name (10000)" is far past any real folder: give up, never spin

_claims_lock = threading.Lock()
# claimed path -> (owner job id, is a stem without extension); guarded by _claims_lock
_claims: dict[Path, tuple[str, bool]] = {}


def _same_folder(a: Path, b: Path) -> bool:
    """Case-insensitive, as on the default macOS and Windows file systems."""
    return str(a).casefold() == str(b).casefold()


def _related(a: Path, a_stem: bool, b: Path, b_stem: bool) -> bool:
    """``a`` and ``b`` would write the same file: same name, or a stem and that stem plus
    ONE extension (``Song`` / ``Song.m4a``). Only exact names count, so adding `` (n)``
    to a candidate always ends a conflict. Case-insensitive on the whole path."""
    if not _same_folder(a.parent, b.parent):
        return False
    x, y = a.name.casefold(), b.name.casefold()
    if x == y:
        return True
    if a_stem == b_stem:
        return False
    stem, file = (x, y) if a_stem else (y, x)
    return "." in file and file.rsplit(".", 1)[0] == stem


def _held_by_other(candidate: Path, stem: bool, owner: str) -> bool:
    return any(o != owner and _related(candidate, stem, p, s) for p, (o, s) in _claims.items())


def has_leftovers(path: Path) -> bool:
    """Something is at ``path`` (even a dangling symlink), or a file named
    ``path.<something>`` is (parts, temp files)."""
    if os.path.lexists(path):
        return True
    if not path.parent.is_dir():
        return False
    prefix = path.name.casefold() + "."
    return any(p.name.casefold().startswith(prefix) for p in path.parent.iterdir())


def claim_path(
    owner: str,
    path: Path,
    *,
    stem: bool = False,
    taken: Callable[[Path], bool] = has_leftovers,
) -> Path:
    """Reserve the first of ``path``, ``path (2)``... for job ``owner`` and return it.

    A candidate is skipped while another job holds it (or a name it would produce) or
    while ``taken(candidate)`` says it is in use on disk. ``stem`` means ``path`` has no
    extension (yt-dlp/music targets), so numbers go at the end of the whole name.
    The disk check runs outside the lock; after ``MAX_CANDIDATES`` names it gives up
    with ``EngineError(DISK)``."""
    for candidate in islice(_numbered(path, stem=stem), MAX_CANDIDATES):
        if taken(candidate):
            continue
        with _claims_lock:
            if not _held_by_other(candidate, stem, owner):
                _claims[candidate] = (owner, stem)
                return candidate
    raise EngineError(
        ErrorCode.DISK, f"No free file name for {path.name} after {MAX_CANDIDATES} tries"
    )


def release_claims(owner: str) -> None:
    """Forget every name job ``owner`` reserved (called when the job ends)."""
    with _claims_lock:
        for path in [p for p, (o, _stem) in _claims.items() if o == owner]:
            del _claims[path]


def move_no_overwrite(source: Path, target: Path, owner: str) -> Path:
    """Move ``source`` to ``target`` without ever replacing an existing file.

    The name is created exclusively first (``O_EXCL``); if something else got there
    (even a dangling symlink), the next free name is claimed and a name that failed is
    never tried again. Works on file systems without hard links. Raises ``OSError``,
    or ``EngineError(DISK)`` when no name is left."""
    wanted, failed = target, set[Path]()
    while True:
        try:
            os.close(os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644))
        except FileExistsError:
            failed.add(target)
            target = claim_path(owner, wanted, taken=lambda p: p in failed or has_leftovers(p))
            continue
        try:
            source.replace(target)
        except OSError:
            target.unlink(missing_ok=True)
            raise
        return target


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
