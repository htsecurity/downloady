from __future__ import annotations

from pathlib import Path

import pytest

from downloady.api.routes_static import resolve_static
from tests.conftest import Api

INDEX = "<!doctype html><html><head><title>Downloady</title></head><body>app</body></html>"


@pytest.fixture
def built(static_dir: Path) -> Path:
    (static_dir / "index.html").write_text(INDEX)
    (static_dir / "assets").mkdir()
    (static_dir / "assets" / "app-1234.js").write_text("console.log('x')")
    (static_dir / "manifest.webmanifest").write_text("{}")
    (static_dir / ".gitkeep").write_text("")
    return static_dir


def test_index_is_served_unchanged_with_no_store(api: Api, built: Path) -> None:
    for path in ("/", "/queue", "/library", "/settings", "/deep/link?x=1", "/index.html"):
        response = api.client.get(path)
        assert response.status_code == 200, path
        assert response.text == INDEX
        assert response.headers["cache-control"] == "no-store"
        assert "script-src 'self'" in response.headers["content-security-policy"]


@pytest.mark.parametrize("host", ["localhost", "localhost:9797", "127.0.0.1:9797", "[::1]:9797"])
def test_html_never_contains_the_token(api: Api, built: Path, host: str) -> None:
    for path in ("/", "/index.html", "/settings"):
        response = api.client.get(path, headers={"Host": host})

        assert response.status_code == 200
        assert api.token not in response.text
        assert "downloady-token" not in response.text


def test_extension_origin_cannot_fetch_the_ui(api: Api, built: Path) -> None:
    origin = "chrome-extension://abcdefghijklmnopabcdefghijklmnop"
    for path in ("/", "/index.html", "/assets/app-1234.js"):
        response = api.client.get(path, headers={"Origin": origin})

        assert response.status_code == 403, path
        assert response.json() == {"detail": "origin_not_allowed"}
        assert "access-control-allow-origin" not in response.headers


def test_assets_are_served_immutable(api: Api, built: Path) -> None:
    asset = api.client.get("/assets/app-1234.js")
    manifest = api.client.get("/manifest.webmanifest")
    missing = api.client.get("/assets/missing.js")

    assert asset.status_code == 200 and asset.text == "console.log('x')"
    assert asset.headers["cache-control"] == "public, max-age=31536000, immutable"
    assert asset.headers["content-type"].startswith("text/javascript")
    assert manifest.headers["content-type"].startswith("application/manifest+json")
    assert missing.status_code == 404


def test_hidden_files_are_not_served(api: Api, built: Path) -> None:
    response = api.client.get("/.gitkeep")

    assert response.status_code == 200
    assert response.text == INDEX  # SPA fallback, not the dotfile


def test_unknown_api_path_is_json_404(api: Api, built: Path) -> None:
    for path in ("/api", "/api/nope", "/api/jobs/x/unknown"):
        response = api.client.get(path, headers=api.auth)
        assert response.status_code in {404, 405}, path
        assert response.headers["content-type"] == "application/json"
        assert api.token not in response.text


def test_not_built_page_when_index_is_missing(api: Api) -> None:
    response = api.client.get("/")

    assert response.status_code == 200
    assert "pnpm build:web" in response.text
    assert api.token not in response.text
    assert "<script" not in response.text


@pytest.mark.parametrize(
    "raw_path",
    [
        "/../../../../etc/passwd",
        "/%2e%2e/%2e%2e/%2e%2e/etc/passwd",
        "/assets/..%2f..%2f..%2fetc%2fpasswd",
        "//etc/passwd",
        "/..%5c..%5cwindows%5cwin.ini",
    ],
)
def test_traversal_attempts_never_leave_static_dir(
    api: Api, built: Path, tmp_path: Path, raw_path: str
) -> None:
    secret = tmp_path / "secret.txt"
    secret.write_text("TOP-SECRET")

    response = api.client.get(raw_path)

    assert "TOP-SECRET" not in response.text
    assert "root:" not in response.text


@pytest.mark.parametrize(
    "raw",
    [
        "../secret.txt",
        "assets/../../secret.txt",
        "/etc/passwd",
        "..\\secret.txt",
        "assets\\..\\..\\secret.txt",
        "C:/Windows/win.ini",
        "assets/\x00.js",
        ".gitkeep",
        "",
        "assets/",
        "link.txt",
    ],
)
def test_resolve_static_rejects_unsafe_paths(built: Path, tmp_path: Path, raw: str) -> None:
    (tmp_path / "secret.txt").write_text("TOP-SECRET")
    (built / "link.txt").symlink_to(tmp_path / "secret.txt")

    assert resolve_static(built, raw) is None


def test_resolve_static_accepts_real_files(built: Path) -> None:
    assert (
        resolve_static(built, "assets/app-1234.js") == (built / "assets" / "app-1234.js").resolve()
    )
