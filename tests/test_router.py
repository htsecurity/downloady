from __future__ import annotations

from pathlib import Path

import pytest

from downloady.engines.base import DownloadContext, EngineError
from downloady.engines.router import EngineRouter, SupportsUrl, should_fall_back
from downloady.models import ErrorCode, InspectResult, MediaKind, NewLibraryItem, Settings


class FakeEngine:
    def __init__(self, name: str, error: EngineError | None = None) -> None:
        self.name = name
        self.error = error
        self.calls: list[str] = []

    def inspect(self, url: str, settings: Settings) -> InspectResult:
        self.calls.append(url)
        if self.error is not None:
            raise self.error
        return InspectResult(
            url=url, platform="generic", platform_name="Web", engine=self.name, kind=MediaKind.FILE
        )

    def download(self, ctx: DownloadContext) -> list[NewLibraryItem]:
        return []


class FakeGallery(FakeEngine):
    def __init__(self, supported: bool, error: EngineError | None = None) -> None:
        super().__init__("gallery", error)
        self.supported = supported

    def supports(self, url: str) -> bool:
        return self.supported


UNSUPPORTED = EngineError(ErrorCode.UNSUPPORTED_URL, "Unsupported URL: https://x")
NO_VIDEO = EngineError(ErrorCode.UNKNOWN, "[twitter] 1: No video could be found in this tweet")
BOT = EngineError(ErrorCode.BOT_CHECK, "Sign in to confirm you're not a bot")
URL = "https://example.org/post/1"


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(download_dir=str(tmp_path))


def _router(
    ytdlp_error: EngineError | None = None,
    *,
    gallery_supported: bool = True,
    gallery_error: EngineError | None = None,
    direct_error: EngineError | None = None,
) -> tuple[EngineRouter, dict[str, FakeEngine]]:
    engines: dict[str, FakeEngine] = {
        "music": FakeEngine("music"),
        "ytdlp": FakeEngine("ytdlp", ytdlp_error),
        "gallery": FakeGallery(gallery_supported, gallery_error),
        "direct": FakeEngine("direct", direct_error),
    }
    return EngineRouter(list(engines.values())), engines


@pytest.mark.parametrize(
    "url",
    [
        "https://open.spotify.com/track/synthetic",
        "https://www.deezer.com/track/1",
        "https://music.apple.com/us/album/x/1?i=2",
    ],
)
def test_music_services_go_to_the_music_engine(settings: Settings, url: str) -> None:
    router, engines = _router()

    result = router.inspect(url, settings)

    assert result.engine == "music"
    assert engines["ytdlp"].calls == []


def test_everything_else_goes_to_ytdlp(settings: Settings) -> None:
    router, engines = _router()

    result = router.inspect("https://www.youtube.com/watch?v=synthetic01", settings)

    assert result.engine == "ytdlp"
    assert engines["gallery"].calls == []


@pytest.mark.parametrize("error", [UNSUPPORTED, NO_VIDEO])
def test_ytdlp_unsupported_or_no_video_falls_back_to_gallery(
    settings: Settings, error: EngineError
) -> None:
    router, engines = _router(error)

    result = router.inspect(URL, settings)

    assert result.engine == "gallery"
    assert engines["direct"].calls == []


def test_gallery_is_skipped_when_it_does_not_know_the_site(settings: Settings) -> None:
    router, engines = _router(UNSUPPORTED, gallery_supported=False)

    result = router.inspect(URL, settings)

    assert result.engine == "direct"
    assert engines["gallery"].calls == []


def test_gallery_failure_falls_back_to_direct(settings: Settings) -> None:
    router, _engines = _router(
        UNSUPPORTED, gallery_error=EngineError(ErrorCode.UNAVAILABLE, "no files")
    )

    assert router.inspect(URL, settings).engine == "direct"


def test_nothing_works_raises_unsupported(settings: Settings) -> None:
    router, _engines = _router(
        UNSUPPORTED,
        gallery_supported=False,
        direct_error=EngineError(ErrorCode.UNSUPPORTED_URL, "This link is a web page"),
    )

    with pytest.raises(EngineError) as info:
        router.inspect(URL, settings)

    assert info.value.code is ErrorCode.UNSUPPORTED_URL
    assert "Unsupported URL" in info.value.message


@pytest.mark.parametrize(
    "error",
    [
        BOT,
        EngineError(ErrorCode.NETWORK, "timed out"),
        EngineError(ErrorCode.UNAVAILABLE, "Video unavailable"),
        EngineError(ErrorCode.LOGIN_REQUIRED, "Private video"),
    ],
)
def test_real_ytdlp_failures_are_not_hidden_by_fallbacks(
    settings: Settings, error: EngineError
) -> None:
    router, engines = _router(error)

    with pytest.raises(EngineError) as info:
        router.inspect(URL, settings)

    assert info.value is error
    assert engines["gallery"].calls == [] and engines["direct"].calls == []


def test_router_without_fallback_engines(settings: Settings) -> None:
    router = EngineRouter([FakeEngine("ytdlp", UNSUPPORTED)])

    with pytest.raises(EngineError) as info:
        router.inspect(URL, settings)

    assert info.value.code is ErrorCode.UNSUPPORTED_URL


def test_gallery_without_supports_method_is_skipped(settings: Settings) -> None:
    gallery = FakeEngine("gallery")
    router = EngineRouter([FakeEngine("ytdlp", UNSUPPORTED), gallery, FakeEngine("direct")])

    assert router.inspect(URL, settings).engine == "direct"
    assert gallery.calls == []


def test_get_returns_engines_by_name() -> None:
    router, engines = _router()

    assert router.get("direct") is engines["direct"]
    with pytest.raises(EngineError) as info:
        router.get("nope")
    assert info.value.code is ErrorCode.UNSUPPORTED_URL


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("No video formats found!", True),
        ("[instagram] x: There is no video in this post", True),
        ("[reddit] x: No media found", True),
        ("[twitter] 1: No video could be found in this tweet", True),
        ("Video unavailable", False),
        ("HTTP Error 404: Not Found", False),
    ],
)
def test_should_fall_back(message: str, expected: bool) -> None:
    assert should_fall_back(EngineError(ErrorCode.UNKNOWN, message)) is expected


def test_default_router_has_all_four_engines() -> None:
    router = EngineRouter()

    names = [router.get(name).name for name in ("music", "ytdlp", "gallery", "direct")]

    assert names == ["music", "ytdlp", "gallery", "direct"]
    assert isinstance(router.get("gallery"), SupportsUrl)
