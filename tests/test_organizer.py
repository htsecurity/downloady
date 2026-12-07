from __future__ import annotations

import threading
from collections.abc import Callable
from pathlib import Path

import pytest

from downloady.engines.base import EngineError
from downloady.models import ErrorCode, MediaKind, PathTemplates, Settings
from downloady.organizer import (
    build_target,
    claim_path,
    move_no_overwrite,
    release_claims,
    render_template,
    sanitize_component,
    unique_path,
    write_playlist_m3u,
)
from tests.conftest import Dirs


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


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (".hidden", "hidden"),
        ("...dots", "dots"),
        (". .config", "config"),
        (" ..bashrc", "bashrc"),
        (".. ..", "_"),
        ("v1.2 notes", "v1.2 notes"),
    ],
)
def test_sanitize_component_never_starts_with_a_dot(raw: str, expected: str) -> None:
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


def test_build_target_refuses_a_link_into_a_hidden_folder_inside_the_root(
    tmp_path: Path,
) -> None:
    root = tmp_path / "root"
    (root / ".ssh").mkdir(parents=True)
    (root / "Videos").symlink_to(root / ".ssh")

    with pytest.raises(EngineError) as info:
        build_target(make_settings(root), MediaKind.VIDEO, {"platform": "yt", "title": "x"})

    assert info.value.code is ErrorCode.DISK
    assert "hidden" in info.value.message


def test_build_target_refuses_downloadys_own_folders(tmp_path: Path, downloady_dirs: Dirs) -> None:
    # The library root contains the app's config folder; a template points into it.
    settings = make_settings(downloady_dirs.config.parent, video="config/{title}")

    with pytest.raises(EngineError) as info:
        build_target(settings, MediaKind.VIDEO, {"title": "settings.json"})

    assert info.value.code is ErrorCode.DISK


@pytest.mark.parametrize("value", [".ssh", "..", "...config", ". hidden"])
def test_fields_never_render_hidden_path_parts(tmp_path: Path, value: str) -> None:
    root = tmp_path / "lib"
    settings = make_settings(root, video="{uploader}/{title}")

    target = build_target(settings, MediaKind.VIDEO, {"uploader": value, "title": value})

    relative = target.relative_to(root.resolve())
    assert not any(part.startswith(".") for part in relative.parts)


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


# --------------------------------------------------------------------------- path claims


def test_claim_gives_each_job_its_own_free_name(tmp_path: Path) -> None:
    # Arrange
    wanted = tmp_path / "report.pdf"

    # Act
    first = claim_path("job-a", wanted)
    second = claim_path("job-b", wanted)
    again = claim_path("job-a", wanted)

    # Assert
    assert first == wanted
    assert second == tmp_path / "report (2).pdf"
    assert again == first


def test_claim_skips_existing_files_and_their_leftovers(tmp_path: Path) -> None:
    (tmp_path / "a.pdf").write_bytes(b"x")
    (tmp_path / "b.pdf.job-x.part").write_bytes(b"x")

    assert claim_path("job-a", tmp_path / "a.pdf") == tmp_path / "a (2).pdf"
    assert claim_path("job-a", tmp_path / "b.pdf") == tmp_path / "b (2).pdf"


def test_claim_stem_numbers_after_the_whole_name(tmp_path: Path) -> None:
    stem = tmp_path / "Mr. Smith [id1]"

    first = claim_path("job-a", stem, stem=True)
    second = claim_path("job-b", stem, stem=True)

    assert first == stem
    assert second == tmp_path / "Mr. Smith [id1] (2)"


def test_claimed_stem_blocks_files_named_after_it(tmp_path: Path) -> None:
    claim_path("job-a", tmp_path / "Song", stem=True)

    assert claim_path("job-b", tmp_path / "Song.m4a") == tmp_path / "Song (2).m4a"
    assert claim_path("job-b", tmp_path / "SONG", stem=True) == tmp_path / "SONG (2)"


def test_released_claims_are_free_again(tmp_path: Path) -> None:
    wanted = tmp_path / "clip.mp4"
    claim_path("job-a", wanted)

    release_claims("job-a")

    assert claim_path("job-b", wanted) == wanted


def test_claims_from_many_threads_never_collide(tmp_path: Path) -> None:
    # Arrange
    wanted = tmp_path / "same.bin"
    results: list[Path] = []
    barrier = threading.Barrier(16)

    def claim(owner: str) -> None:
        barrier.wait()
        results.append(claim_path(owner, wanted))

    threads = [threading.Thread(target=claim, args=(f"job-{i}",)) for i in range(16)]

    # Act
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    # Assert
    assert len(set(results)) == 16


def test_move_no_overwrite_never_replaces_an_existing_file(tmp_path: Path) -> None:
    # Arrange: another writer creates the claimed name before the move.
    source = tmp_path / "work.part"
    source.write_bytes(b"new")
    wanted = claim_path("job-a", tmp_path / "song.opus")
    wanted.write_bytes(b"someone else")

    # Act
    final = move_no_overwrite(source, wanted, "job-a")

    # Assert
    assert final == tmp_path / "song (2).opus"
    assert final.read_bytes() == b"new"
    assert wanted.read_bytes() == b"someone else"
    assert not source.exists()


# --------------------------------------------------------------------------- claims: no hangs

HANG_TIMEOUT = 5.0


def _finishes(work: Callable[[], object]) -> object:
    """Run ``work`` in a daemon thread and fail (instead of hanging) if it never returns."""
    outcome: list[object] = []
    errors: list[BaseException] = []

    def run() -> None:
        try:
            outcome.append(work())
        except BaseException as exc:  # re-raised in the test thread
            errors.append(exc)

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    thread.join(HANG_TIMEOUT)
    assert not thread.is_alive(), "did not finish: endless loop"
    if errors:
        raise errors[0]
    return outcome[0]


@pytest.mark.parametrize("kind", ["dangling", "loop"])
def test_claim_skips_a_dangling_symlink_or_a_symlink_loop(tmp_path: Path, kind: str) -> None:
    wanted = tmp_path / "Song.m4a"
    wanted.symlink_to(tmp_path / ("gone.m4a" if kind == "dangling" else "Song.m4a"))

    assert claim_path("job-a", wanted) == tmp_path / "Song (2).m4a"
    assert unique_path(wanted) == tmp_path / "Song (2).m4a"


@pytest.mark.parametrize("kind", ["dangling", "loop"])
def test_move_no_overwrite_passes_a_symlink_at_the_target(tmp_path: Path, kind: str) -> None:
    # Arrange: the claim happened before the link appeared (or ignored it).
    source = tmp_path / ".downloady-job.m4a"
    source.write_bytes(b"new")
    wanted = tmp_path / "Song.m4a"
    claim_path("job-a", wanted)
    wanted.symlink_to(tmp_path / ("gone.m4a" if kind == "dangling" else "Song.m4a"))

    # Act
    final = _finishes(lambda: move_no_overwrite(source, wanted, "job-a"))

    # Assert
    assert final == tmp_path / "Song (2).m4a"
    assert (tmp_path / "Song (2).m4a").read_bytes() == b"new"
    assert wanted.is_symlink()


def test_move_no_overwrite_never_retries_a_name_that_failed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Arrange: the disk check says every name is free, but O_EXCL keeps failing on it.
    source = tmp_path / "work.part"
    source.write_bytes(b"new")
    wanted = tmp_path / "song.opus"
    wanted.write_bytes(b"old")
    monkeypatch.setattr("downloady.organizer.has_leftovers", lambda _p: False)

    # Act
    final = _finishes(lambda: move_no_overwrite(source, wanted, "job-a"))

    # Assert
    assert final == tmp_path / "song (2).opus"
    assert wanted.read_bytes() == b"old"


@pytest.mark.parametrize(
    ("held", "held_stem", "wanted", "wanted_stem"),
    [
        ("Vol", True, "Vol. 2", True),
        ("Lección 2", True, "Lección 2.1 Variables", True),
        ("Vol", True, "Vol. 2.m4a", False),
        ("v1.2", False, "v1.2.3.zip", False),
    ],
)
def test_a_held_name_that_is_a_prefix_does_not_block_a_longer_name(
    tmp_path: Path, held: str, held_stem: bool, wanted: str, wanted_stem: bool
) -> None:
    claim_path("job-a", tmp_path / held, stem=held_stem)

    claimed = _finishes(lambda: claim_path("job-b", tmp_path / wanted, stem=wanted_stem))

    assert claimed == tmp_path / wanted
    release_claims("job-b")  # the lock is free again
    assert claim_path("job-c", tmp_path / "other") == tmp_path / "other"


def test_claims_compare_parent_folders_ignoring_case(tmp_path: Path) -> None:
    first = claim_path("job-a", tmp_path / "Band" / "Greatest Hits" / "01 - Song", stem=True)
    second = claim_path("job-b", tmp_path / "Band" / "Greatest hits" / "01 - Song", stem=True)

    assert first.name == "01 - Song"
    assert second.name == "01 - Song (2)"


def test_claim_gives_up_with_a_disk_error_instead_of_spinning(tmp_path: Path) -> None:
    with pytest.raises(EngineError) as info:
        _finishes(lambda: claim_path("job-a", tmp_path / "x.bin", taken=lambda _p: True))

    assert info.value.code is ErrorCode.DISK
