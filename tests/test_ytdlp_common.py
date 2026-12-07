from __future__ import annotations

import threading
from pathlib import Path

import pytest

from downloady.engines.base import DownloadContext, EngineError, JobCancelledError, ProgressUpdate
from downloady.engines.ytdlp_common import (
    base_params,
    classify_message,
    make_postprocessor_hook,
    make_progress_hook,
    map_error,
)
from downloady.models import ErrorCode, JobOptions, JobPhase, Preset, Settings


@pytest.mark.parametrize(
    ("message", "code"),
    [
        (
            "ERROR: [youtube] x: Sign in to confirm you’re not a bot. Use --cookies",
            ErrorCode.BOT_CHECK,
        ),
        ("ERROR: Unsupported URL: https://example.com", ErrorCode.UNSUPPORTED_URL),
        (
            "ERROR: [youtube] x: Private video. Sign in if you've been granted access",
            ErrorCode.LOGIN_REQUIRED,
        ),
        ("ERROR: [youtube] x: Sign in to confirm your age", ErrorCode.LOGIN_REQUIRED),
        ("The uploader has not made this video available in your country", ErrorCode.GEO_BLOCKED),
        ("ERROR: [youtube] x: Video unavailable", ErrorCode.UNAVAILABLE),
        ("This video is DRM protected", ErrorCode.DRM),
        ("HTTP Error 429: Too Many Requests", ErrorCode.RATE_LIMITED),
        ("ffprobe and ffmpeg not found. Please install", ErrorCode.FFMPEG_MISSING),
        ("[Errno 28] No space left on device", ErrorCode.DISK),
        ("Unable to download webpage: <urlopen error timed out>", ErrorCode.NETWORK),
        ("something odd", ErrorCode.UNKNOWN),
    ],
)
def test_classify_message(message: str, code: ErrorCode) -> None:
    assert classify_message(message) == code


def test_map_error_keeps_engine_errors_and_unwraps_exc_info() -> None:
    original = EngineError(ErrorCode.NO_MATCH, "x")
    assert map_error(original) is original

    class WrappedError(Exception):
        exc_info = (JobCancelledError, JobCancelledError(), None)

    assert map_error(WrappedError("wrapped")).code == ErrorCode.CANCELED
    mapped = map_error(RuntimeError("\x1b[0;31mERROR:\x1b[0m Video unavailable"))
    assert mapped.code == ErrorCode.UNAVAILABLE
    assert mapped.message == "Video unavailable"


def _ctx(tmp_path: Path, updates: list[ProgressUpdate]) -> DownloadContext:
    return DownloadContext(
        job_id="j",
        url="https://example.com",
        preset=Preset.AUTO,
        options=JobOptions(),
        settings=Settings(download_dir=str(tmp_path)),
        thumbs_dir=tmp_path,
        report=updates.append,
        cancel_event=threading.Event(),
    )


def test_progress_hook_reports_overall_progress_across_parts(tmp_path: Path) -> None:
    updates: list[ProgressUpdate] = []
    ctx = _ctx(tmp_path, updates)
    hook = make_progress_hook(ctx, parts=2)
    hook(
        {
            "status": "downloading",
            "filename": "v",
            "downloaded_bytes": 50,
            "total_bytes": 100,
            "speed": 10.0,
            "eta": 5,
        }
    )
    hook({"status": "finished", "filename": "v"})
    hook(
        {
            "status": "downloading",
            "filename": "a",
            "downloaded_bytes": 50,
            "total_bytes_estimate": 100,
        }
    )
    assert updates[0].progress == pytest.approx(0.25)
    assert updates[0].phase == JobPhase.DOWNLOADING
    assert updates[0].speed == 10.0
    assert updates[1].progress == pytest.approx(0.5)
    assert updates[2].progress == pytest.approx(0.75)


def test_progress_hook_raises_when_cancelled(tmp_path: Path) -> None:
    ctx = _ctx(tmp_path, [])
    hook = make_progress_hook(ctx)
    ctx.cancel_event.set()
    with pytest.raises(JobCancelledError):
        hook({"status": "downloading"})


def test_postprocessor_hook_sets_processing(tmp_path: Path) -> None:
    updates: list[ProgressUpdate] = []
    hook = make_postprocessor_hook(_ctx(tmp_path, updates))
    hook({"status": "started"})
    assert updates == [ProgressUpdate(phase=JobPhase.PROCESSING)]


def test_base_params_cookies(tmp_path: Path) -> None:
    plain = base_params(Settings(download_dir=str(tmp_path)))
    assert "cookiesfrombrowser" not in plain
    assert plain["noprogress"] is True
    with_cookies = base_params(Settings(download_dir=str(tmp_path), cookies_from_browser="firefox"))
    assert with_cookies["cookiesfrombrowser"][0] == "firefox"
