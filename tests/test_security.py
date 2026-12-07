from __future__ import annotations

import logging
import os
import stat
from pathlib import Path

import pytest

from downloady.security import (
    CONTENT_SECURITY_POLICY,
    InvalidTokenError,
    allowed_hosts,
    check_env_token,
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
    monkeypatch.setenv("DOWNLOADY_TOKEN", "  fixed-token-0123456789  ")

    assert load_or_create_token(tmp_path / "token") == "fixed-token-0123456789"
    assert not (tmp_path / "token").exists()


@pytest.mark.parametrize(
    "value",
    [
        "short-token",
        "x" * 15,
        "correct horse battery staple",
        "tab\tinside-0123456789",
        "accent-\u00f1-0123456789",
        "bell-\x07-0123456789",
        "del-\x7f-0123456789",
        "y" * 513,
    ],
)
def test_env_token_must_be_long_printable_ascii_without_spaces(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv("DOWNLOADY_TOKEN", value)

    with pytest.raises(InvalidTokenError) as exc:
        load_or_create_token(tmp_path / "token")

    assert "DOWNLOADY_TOKEN" in str(exc.value)
    assert value not in str(exc.value)  # never echo the secret
    assert not (tmp_path / "token").exists()


def test_env_token_of_exactly_sixteen_printable_characters_is_accepted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    value = "!~" + "a" * 14
    monkeypatch.setenv("DOWNLOADY_TOKEN", value)

    assert load_or_create_token(tmp_path / "token") == value


def test_env_token_of_exactly_512_characters_is_accepted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    value = "z" * 512  # the longest token the web UI and the extension accept
    monkeypatch.setenv("DOWNLOADY_TOKEN", value)

    assert load_or_create_token(tmp_path / "token") == value


def test_check_env_token_refuses_a_trailing_newline() -> None:
    with pytest.raises(InvalidTokenError):
        check_env_token("trailing-newline-0123456789\n")


def test_blank_env_token_falls_back_to_the_token_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DOWNLOADY_TOKEN", "   ")

    token = load_or_create_token(tmp_path / "token")

    assert (tmp_path / "token").read_text().strip() == token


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
    events = "/api/events"
    assert extract_token("POST", "/api/jobs", headers, {"token": "q"}) == "h"
    assert extract_token("GET", "/api/settings", headers, {}) == "h"
    assert extract_token("GET", events, {}, {"token": "q"}) == "q"
    assert extract_token("HEAD", events, {}, {"token": "q"}) is None  # no route answers HEAD
    assert extract_token("POST", events, {}, {"token": "q"}) is None
    assert extract_token("GET", "/api/settings", {}, {"token": "q"}) is None


@pytest.mark.parametrize(
    ("path", "ok"),
    [
        ("/api/events", True),
        ("/api/library/abc123/file", True),
        ("/api/library/abc123/thumbnail", True),
        ("/api/library/abc123", False),
        ("/api/library/abc123/reveal", False),
        ("/api/library/a/b/file", False),
        ("/api/library//file", False),
        ("/api/library/abc/file/", False),
        ("/api/events/", False),
        ("/api/settings", False),
        ("/api/jobs", False),
        ("/api/system", False),
        ("/api/library", False),
    ],
)
def test_query_token_allowed_only_for_media_and_events(path: str, ok: bool) -> None:
    found = extract_token("GET", path, {}, {"token": "q"})

    assert (found == "q") is ok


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


def test_rejected_origin_log_line_escapes_control_characters(
    api: Api, caplog: pytest.LogCaptureFixture
) -> None:
    forged = "/x%0AOpen this link:%0D%0Ahttp://127.0.0.1:9797/%23token=FAKE%1B[2K"

    with caplog.at_level(logging.WARNING, logger="downloady.security"):
        response = api.client.get(forged, headers={"Origin": "http://evil.example"})

    assert response.status_code == 403
    [record] = [r for r in caplog.records if r.name == "downloady.security"]
    message = record.getMessage()
    assert "Open this link" in message
    assert not any(char in message for char in "\n\r\x1b")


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


def test_query_token_only_works_for_media_and_events(api: Api) -> None:
    settings = api.client.get(f"/api/settings?token={api.token}")
    jobs = api.client.get(f"/api/jobs?token={api.token}")
    system = api.client.get(f"/api/system?token={api.token}")
    post = api.client.post(f"/api/jobs?token={api.token}", json={"urls": ["https://e.com/ok/1"]})
    put = api.client.put(f"/api/settings?token={api.token}", json={"download_dir": "/tmp"})
    missing_file = api.client.get(f"/api/library/nope/file?token={api.token}")
    missing_thumb = api.client.get(f"/api/library/nope/thumbnail?token={api.token}")
    wrong_file = api.client.get("/api/library/nope/file?token=wrong")

    for response in (settings, jobs, system, post, put, wrong_file):
        assert response.status_code == 401
        assert response.json() == {"detail": "invalid_token"}
    assert missing_file.status_code == 404  # authenticated, then not found
    assert missing_thumb.status_code == 404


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


@pytest.mark.parametrize(
    "origin",
    [
        "chrome-extension://abcdefghijklmnopabcdefghijklmnop",
        "moz-extension://0b3c3c1e-1111-2222-3333-444455556666",
        "safari-web-extension://ABCDEF",
    ],
)
@pytest.mark.parametrize("path", ["/", "/settings", "/index.html", "/manifest.webmanifest"])
def test_extension_origin_is_rejected_outside_api(api: Api, origin: str, path: str) -> None:
    response = api.client.get(path, headers={"Origin": origin})
    preflight = api.client.options(
        path, headers={"Origin": origin, "Access-Control-Request-Method": "GET"}
    )

    for result in (response, preflight):
        assert result.status_code == 403
        assert result.json() == {"detail": "origin_not_allowed"}
        assert "access-control-allow-origin" not in result.headers
        assert api.token not in result.text


def test_extension_origin_gets_cors_on_api_reads(api: Api) -> None:
    origin = "moz-extension://0b3c3c1e-1111-2222-3333-444455556666"
    health = api.client.get("/api/health", headers={"Origin": origin})
    jobs = api.client.get("/api/jobs?limit=1", headers={**api.auth, "Origin": origin})

    assert health.status_code == 200 and jobs.status_code == 200
    assert health.headers["access-control-allow-origin"] == origin
    assert jobs.headers["access-control-allow-origin"] == origin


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
