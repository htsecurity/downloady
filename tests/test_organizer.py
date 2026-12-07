from __future__ import annotations

from pathlib import Path

import pytest

from downloady.engines.base import EngineError
from downloady.models import MediaKind, PathTemplates, Settings
from downloady.organizer import (
    build_target,
    render_template,
    sanitize_component,
    unique_path,
    write_playlist_m3u,
)


def make_settings(root: Path, **templates: str) -> Settings:
    return Settings(download_dir=str(root), templates=PathTemplates(**templates))


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Hello World", "Hello World"),
        ('AC/DC: "Back" <in> |Black|?*', "AC-DC - 'Back' (in) -Black-"),
        ("  spaced   out  ", "spaced out"),
        ("trailing dots...", "trailing dots"),
        ("", "_"),
        (".", "_"),
        ("..", "_"),
        ("CON", "CON_"),
        ("nul.txt", "nul_.txt"),
        ("tab\tand\nnewline\x00", "tab and newline"),
    ],
)
def test_sanitize_component(raw: str, expected: str) -> None:
    assert sanitize_component(raw) == expected


def test_sanitize_component_limits_length_in_bytes() -> None:
    long = "ñ" * 400
    result = sanitize_component(long, max_len=150)
    assert len(result) <= 150
    assert len(result.encode("utf-8")) <= 240


def test_render_template_uses_fallbacks_and_sanitises() -> None:
    path = render_template(
        "Music/{album_artist}/{album}/{track_prefix}{title}",
        {"title": "Song/Name", "artist": "Band", "track_number": None},
    )
    assert path == Path("Music/Band/Singles/Song-Name")


def test_render_template_track_prefix() -> None:
    path = render_template(
        "Music/{album_artist}/{album}/{track_prefix}{title}",
        {"title": "Intro", "artist": "A", "album": "LP", "track_number": 7},
    )
    assert path == Path("Music/A/LP/07 - Intro")


def test_render_template_values_cannot_escape_with_dotdot() -> None:
    path = render_template("Videos/{uploader}/{title}", {"uploader": "..", "title": "../x"})
    assert ".." not in path.parts
    assert path.parts[0] == "Videos"


def test_build_target_is_absolute_inside_root(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    target = build_target(
        settings,
        MediaKind.VIDEO,
        {"platform": "youtube", "uploader": "Blender", "title": "Sprite Fright", "id": "abc"},
    )
    assert target.is_absolute()
    assert target == tmp_path.resolve() / "Videos/youtube/Blender/Sprite Fright [abc]"


def test_build_target_rejects_escape_via_symlink(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    root = tmp_path / "root"
    (root / "Videos").mkdir(parents=True)
    (root / "Videos" / "youtube").symlink_to(outside)
    settings = make_settings(root)
    with pytest.raises(EngineError):
        build_target(settings, MediaKind.VIDEO, {"platform": "youtube", "title": "x", "id": "1"})


def test_unique_path(tmp_path: Path) -> None:
    first = tmp_path / "song.opus"
    assert unique_path(first) == first
    first.write_bytes(b"x")
    second = unique_path(first)
    assert second == tmp_path / "song (2).opus"
    second.write_bytes(b"x")
    assert unique_path(first) == tmp_path / "song (3).opus"


def test_write_playlist_m3u_relative_paths(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    song = tmp_path / "Music" / "A" / "LP" / "01 - One.opus"
    song.parent.mkdir(parents=True)
    song.write_bytes(b"x")
    m3u = write_playlist_m3u(settings, "My: Mix", [str(song)])
    assert m3u is not None
    text = Path(m3u).read_text(encoding="utf-8")
    assert Path(m3u).name == "My - Mix.m3u8"
    assert text.splitlines() == ["#EXTM3U", "../Music/A/LP/01 - One.opus"]


def test_write_playlist_m3u_empty_returns_none(tmp_path: Path) -> None:
    assert write_playlist_m3u(make_settings(tmp_path), "Empty", []) is None


def test_templates_reject_unknown_fields_and_absolute_paths() -> None:
    with pytest.raises(ValueError):
        PathTemplates(video="Videos/{nope}")
    with pytest.raises(ValueError):
        PathTemplates(video="/etc/{title}")
    with pytest.raises(ValueError):
        PathTemplates(video="Videos/../{title}")
    with pytest.raises(ValueError):
        PathTemplates(video="Videos/{title!r}")


def test_prune_empty_dirs_stops_at_root_and_at_non_empty_folders(tmp_path: Path) -> None:
    from downloady.organizer import prune_empty_dirs

    root = tmp_path / "downloads"
    deep = root / "a" / "b" / "c"
    deep.mkdir(parents=True)
    (root / "a" / "keep.txt").write_text("x")
    outside = tmp_path / "elsewhere" / "empty"
    outside.mkdir(parents=True)

    prune_empty_dirs(deep, root)
    prune_empty_dirs(outside, root)  # outside the root: never touched

    assert not (root / "a" / "b").exists()
    assert (root / "a").is_dir()
    assert outside.is_dir()
    prune_empty_dirs(root, root)
    assert root.is_dir()
