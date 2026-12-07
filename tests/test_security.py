from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest

from downloady.security import (
    CONTENT_SECURITY_POLICY,
    allowed_hosts,
    extract_token,
    host_allowed,
    load_or_create_token,
    origin_allowed,
    split_host,
    tokens_equal,
)
from tests.conftest import Api

# --------------------------------------------------------------------------- token file


def test_token_is_created_once_with_owner_only_mode(tmp_path: Path) -> None:
    path = tmp_path / "cfg" / "token"

    first = load_or_create_token(path)
    second = load_or_create_token(path)

    assert first == second
    assert len(first) >= 43  # 32 bytes url-safe base64
    if os.name == "posix":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_env_token_overrides_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DOWNLOADY_TOKEN", "  fixed-token  ")

    assert load_or_create_token(tmp_path / "token") == "fixed-token"
    assert not (tmp_path / "token").exists()


def test_empty_token_file_is_regenerated(tmp_path: Path) -> None:
    path = tmp_path / "token"
    path.write_text("\n")

    token = load_or_create_token(path)

    assert token and path.read_text().strip() == token


@pytest.mark.skipif(os.name != "posix", reason="POSIX permissions")
def test_loose_token_file_permissions_are_tightened(tmp_path: Path) -> None:
    path = tmp_path / "token"
    path.write_text("abc")
    path.chmod(0o644)

    assert load_or_create_token(path) == "abc"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_tokens_equal_and_extract() -> None:
    assert tokens_equal("abc", "abc")
    assert not tokens_equal("abd", "abc")
    assert not tokens_equal(None, "abc")
    assert not tokens_equal("", "abc")
    headers = {"x-downloady-token": "h"}
    assert extract_token("POST", headers, {"token": "q"}) == "h"
    assert extract_token("GET", {}, {"token": "q"}) == "q"
    assert extract_token("POST", {}, {"token": "q"}) is None


# --------------------------------------------------------------------------- host / origin


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("127.0.0.1:9797", ("127.0.0.1", 9797)),
        ("LOCALHOST", ("localhost", None)),
        ("[::1]:80", ("[::1]", 80)),
        ("[::1]", ("[::1]", None)),
        ("localhost.:9797", ("localhost", 9797)),
        ("evil.com:99999", None),
        ("a b", None),
        ("", None),
        ("::1", None),
    ],
)
def test_split_host(raw: str, expected: tuple[str, int | None] | None) -> None:
    assert split_host(raw) == expected


def test_allowed_hosts_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DOWNLOADY_ALLOWED_HOSTS", " NAS.local , downloady.lan ")

    hosts = allowed_hosts()

    assert {"nas.local", "downloady.lan", "127.0.0.1"} <= hosts
    assert host_allowed("nas.local:9797", hosts)
    assert not host_allowed(None, hosts)


@pytest.mark.parametrize(
    ("origin", "host", "ok"),
    [
        ("http://127.0.0.1:9797", "127.0.0.1:9797", True),
        ("http://localhost:9797", "localhost:9797", True),
        ("http://[::1]:9797", "[::1]:9797", True),
        ("http://localhost", "localhost:80", True),
        ("chrome-extension://abcdefghijklmnop", "127.0.0.1:9797", True),
        ("moz-extension://1234-5678", "127.0.0.1:9797", True),
        ("safari-web-extension://ABCD-1234", "127.0.0.1:9797", True),
        ("http://localhost:9797", "127.0.0.1:9797", False),  # different origin
        ("http://127.0.0.1:5000", "127.0.0.1:9797", False),  # another local app
        ("https://evil.com", "127.0.0.1:9797", False),
        ("http://evil.com:9797", "evil.com:9797", False),  # host not allowed
        ("null", "127.0.0.1:9797", False),
        ("chrome-extension://", "127.0.0.1:9797", False),
        ("file://", "127.0.0.1:9797", False),
        ("http://127.0.0.1:9797/path", "127.0.0.1:9797", False),
    ],
)
def test_origin_allowed(origin: str, host: str, ok: bool) -> None:
    assert origin_allowed(origin, host, allowed_hosts([])) is ok


# --------------------------------------------------------------------------- middleware matrix


def test_health_needs_no_token_and_has_security_headers(api: Api) -> None:
    response = api.client.get("/api/health")

    assert response.status_code == 200
    assert response.json() == {"app": "downloady", "version": "0.1.0"}
    assert response.headers["content-security-policy"] == CONTENT_SECURITY_POLICY
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["referrer-policy"] == "no-referrer"
    assert response.headers["x-frame-options"] == "DENY"


@pytest.mark.parametrize(
    "host",
    ["evil.com", "evil.com:9797", "127.0.0.1.nip.io:9797", "localhost.evil.com", "0.0.0.0:9797"],
)
def test_foreign_host_is_rejected_even_with_token(api: Api, host: str) -> None:
    response = api.client.get("/api/settings", headers={**api.auth, "Host": host})

    assert response.status_code == 403
    assert response.json() == {"detail": "host_not_allowed"}
    assert response.headers["x-frame-options"] == "DENY"


def test_dns_rebinding_cannot_read_the_ui_token(api: Api) -> None:
    response = api.client.get("/", headers={"Host": "attacker.example:9797"})

    assert response.status_code == 403
    assert api.token not in response.text


@pytest.mark.parametrize("host", ["localhost:9797", "[::1]:9797", "127.0.0.1"])
def test_loopback_hosts_are_allowed(api: Api, host: str) -> None:
    response = api.client.get("/api/settings", headers={**api.auth, "Host": host})

    assert response.status_code == 200


def test_foreign_origin_is_rejected(api: Api) -> None:
    response = api.client.post(
        "/api/jobs",
        json={"urls": ["https://example.com/ok/1"]},
        headers={**api.auth, "Origin": "https://evil.com"},
    )

    assert response.status_code == 403
    assert response.json() == {"detail": "origin_not_allowed"}


def test_same_origin_post_is_allowed(api: Api) -> None:
    response = api.client.put(
        "/api/settings",
        json=api.client.get("/api/settings", headers=api.auth).json(),
        headers={**api.auth, "Origin": "http://127.0.0.1:9797"},
    )

    assert response.status_code == 200


@pytest.mark.parametrize(
    "headers",
    [{}, {"X-Downloady-Token": "wrong"}, {"X-Downloady-Token": ""}],
)
def test_missing_or_wrong_token_is_401(api: Api, headers: dict[str, str]) -> None:
    response = api.client.get("/api/settings", headers=headers)

    assert response.status_code == 401
    assert response.json() == {"detail": "invalid_token"}


def test_query_token_works_for_get_only(api: Api) -> None:
    get = api.client.get(f"/api/settings?token={api.token}")
    post = api.client.post(f"/api/jobs?token={api.token}", json={"urls": ["https://e.com/ok/1"]})
    put = api.client.put(f"/api/settings?token={api.token}", json={"download_dir": "/tmp"})

    assert get.status_code == 200
    assert post.status_code == 401
    assert put.status_code == 401


def test_extension_origin_gets_cors_and_preflight_without_token(api: Api) -> None:
    origin = "chrome-extension://abcdefghijklmnopabcdefghijklmnop"
    preflight = api.client.options(
        "/api/jobs",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "x-downloady-token,content-type",
        },
    )
    actual = api.client.post(
        "/api/jobs",
        json={"urls": ["https://example.com/ok/1"]},
        headers={**api.auth, "Origin": origin},
    )

    assert preflight.status_code == 200
    assert preflight.headers["access-control-allow-origin"] == origin
    assert "x-downloady-token" in preflight.headers["access-control-allow-headers"].lower()
    assert actual.status_code == 201
    assert actual.headers["access-control-allow-origin"] == origin


def test_web_origin_gets_no_cors_headers(api: Api) -> None:
    response = api.client.get("/api/health", headers={"Origin": "http://127.0.0.1:9797"})

    assert response.status_code == 200
    assert "access-control-allow-origin" not in response.headers


def test_extension_preflight_from_web_page_is_rejected(api: Api) -> None:
    response = api.client.options(
        "/api/jobs",
        headers={"Origin": "https://evil.com", "Access-Control-Request-Method": "POST"},
    )

    assert response.status_code == 403
