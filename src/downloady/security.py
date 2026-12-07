"""Pairing token, Host/Origin checks and security headers (see docs/api.md).

The server only binds to 127.0.0.1, but any web page the user visits can still send
requests to it. The defences are layered:

* Host allowlist: blocks DNS rebinding (``evil.com`` resolving to 127.0.0.1).
* Origin check: blocks cross-site form posts / fetches from web pages.
* Pairing token on every ``/api`` route except health. The server never writes it into
  a response: the UI gets it from the ``#token=`` link printed by ``downloady serve``.
* CORS only for browser-extension origins, and only on ``/api`` paths; an extension
  origin on any other path is refused.
"""

from __future__ import annotations

import hmac
import json
import logging
import os
import re
import secrets
from collections.abc import Iterable, Mapping
from pathlib import Path
from urllib.parse import urlsplit

from starlette.middleware.cors import CORSMiddleware
from starlette.types import ASGIApp, Message, Receive, Scope, Send

log = logging.getLogger(__name__)

TOKEN_HEADER = "X-Downloady-Token"  # noqa: S105 (a header name)
TOKEN_QUERY = "token"  # noqa: S105 (a query parameter name)
ENV_TOKEN = "DOWNLOADY_TOKEN"  # noqa: S105 (an env var name)
ENV_ALLOWED_HOSTS = "DOWNLOADY_ALLOWED_HOSTS"
LOOPBACK_HOSTS: frozenset[str] = frozenset({"127.0.0.1", "localhost", "[::1]"})
EXTENSION_SCHEMES: frozenset[str] = frozenset(
    {"chrome-extension", "moz-extension", "safari-web-extension"}
)
EXTENSION_ORIGIN_REGEX = (
    r"^(chrome-extension|moz-extension|safari-web-extension)://[A-Za-z0-9._-]+$"
)
QUERY_TOKEN_METHODS: frozenset[str] = frozenset({"GET"})  # these routes do not answer HEAD
# ``?token=`` only where a header cannot be set: <video>/<img> src, download links, SSE.
QUERY_TOKEN_PATH = re.compile(r"^/api/(?:events|library/[^/]+/(?:file|thumbnail))$")
API_PREFIX = "/api"

CONTENT_SECURITY_POLICY = (
    "default-src 'self'; img-src 'self' https: data: blob:; media-src 'self' blob:; "
    "connect-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self'; "
    "frame-ancestors 'none'"
)
SECURITY_HEADERS: tuple[tuple[bytes, bytes], ...] = (
    (b"content-security-policy", CONTENT_SECURITY_POLICY.encode()),
    (b"x-content-type-options", b"nosniff"),
    (b"referrer-policy", b"no-referrer"),
    (b"x-frame-options", b"DENY"),
)
MIN_ENV_TOKEN_LENGTH = 16
MAX_ENV_TOKEN_LENGTH = 512
# Printable ASCII without spaces: what the UI and the extension accept, and header-safe.
_ENV_TOKEN_RE = re.compile(r"[\x21-\x7e]+")
_HOST_RE = re.compile(r"^(\[[0-9a-f:.]+\]|[a-z0-9._-]+)(?::(\d{1,5}))?$")

# --------------------------------------------------------------------------- token


class InvalidTokenError(ValueError):
    """``DOWNLOADY_TOKEN`` has a format the clients cannot use. The message never
    contains the value."""


def generate_token() -> str:
    return secrets.token_urlsafe(32)


def check_env_token(value: str) -> str:
    """Refuse a ``DOWNLOADY_TOKEN`` the web UI and the extension would reject."""
    if len(value) < MIN_ENV_TOKEN_LENGTH:
        raise InvalidTokenError(
            f"{ENV_TOKEN} is too short: use at least {MIN_ENV_TOKEN_LENGTH} characters."
        )
    if len(value) > MAX_ENV_TOKEN_LENGTH:
        raise InvalidTokenError(
            f"{ENV_TOKEN} is too long: use at most {MAX_ENV_TOKEN_LENGTH} characters."
        )
    if not _ENV_TOKEN_RE.fullmatch(value):
        raise InvalidTokenError(
            f"{ENV_TOKEN} may only contain printable ASCII characters without spaces."
        )
    return value


def load_or_create_token(path: Path) -> str:
    """``DOWNLOADY_TOKEN`` if set (validated), else the token file (created 0600 on first
    run). Raises ``InvalidTokenError`` for a malformed ``DOWNLOADY_TOKEN``."""
    fixed = os.environ.get(ENV_TOKEN, "").strip()
    if fixed:
        return check_env_token(fixed)
    existing = _read_token(path)
    if existing:
        return existing
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    token = generate_token()
    path.unlink(missing_ok=True)  # an empty/corrupt file is replaced
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:  # another process created it first
        return _read_token(path) or token
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(token + "\n")
    return token


def _read_token(path: Path) -> str | None:
    try:
        token = path.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return None
    if token and os.name == "posix" and path.stat().st_mode & 0o077:
        path.chmod(0o600)
    return token or None


def tokens_equal(given: str | None, expected: str) -> bool:
    """Constant-time comparison."""
    if not given:
        return False
    return hmac.compare_digest(given.encode("utf-8"), expected.encode("utf-8"))


def extract_token(
    method: str, path: str, headers: Mapping[str, str], query: Mapping[str, str]
) -> str | None:
    """Header for every route; ``?token=`` only for GET on media files, thumbnails and
    ``/api/events`` (``QUERY_TOKEN_PATH``)."""
    header = headers.get(TOKEN_HEADER.lower()) or headers.get(TOKEN_HEADER)
    if header:
        return header
    if method.upper() in QUERY_TOKEN_METHODS and QUERY_TOKEN_PATH.match(path):
        return query.get(TOKEN_QUERY)
    return None


def is_api_path(path: str) -> bool:
    return path == API_PREFIX or path.startswith(API_PREFIX + "/")


def is_extension_origin(origin: str) -> bool:
    try:
        return urlsplit(origin.strip()).scheme.lower() in EXTENSION_SCHEMES
    except ValueError:
        return False


# --------------------------------------------------------------------------- host / origin


def allowed_hosts(extra: Iterable[str] | None = None) -> frozenset[str]:
    """Loopback names plus ``DOWNLOADY_ALLOWED_HOSTS`` (comma separated)."""
    raw = os.environ.get(ENV_ALLOWED_HOSTS, "") if extra is None else ",".join(extra)
    names = {part.strip().lower().rstrip(".") for part in raw.split(",") if part.strip()}
    return LOOPBACK_HOSTS | frozenset(names)


def split_host(value: str) -> tuple[str, int | None] | None:
    """``"Example.com:80"`` -> ``("example.com", 80)``; ``"[::1]"`` -> ``("[::1]", None)``."""
    match = _HOST_RE.match(value.strip().lower())
    if not match:
        return None
    port = int(match.group(2)) if match.group(2) else None
    if port is not None and not 0 < port < 65536:
        return None
    return match.group(1).rstrip("."), port


def host_allowed(host_header: str | None, allowed: frozenset[str]) -> bool:
    if not host_header:
        return False
    parsed = split_host(host_header)
    return parsed is not None and parsed[0] in allowed


def origin_allowed(origin: str, host_header: str, allowed: frozenset[str]) -> bool:
    """Extension origins, or the server's own origin (same host:port as the request)."""
    try:
        parts = urlsplit(origin.strip())
    except ValueError:
        return False
    scheme = parts.scheme.lower()
    if scheme in EXTENSION_SCHEMES:
        return bool(parts.netloc) and not parts.path.strip("/")
    if scheme not in {"http", "https"} or parts.path not in {"", "/"}:
        return False
    origin_host = split_host(parts.netloc)
    request_host = split_host(host_header)
    if origin_host is None or request_host is None or origin_host[0] not in allowed:
        return False
    default_port = 443 if scheme == "https" else 80
    return (origin_host[0], origin_host[1] or default_port) == (
        request_host[0],
        request_host[1] or default_port,
    )


def _header(scope: Scope, name: bytes) -> str | None:
    for key, value in scope.get("headers", []):
        if key.lower() == name:
            return bytes(value).decode("latin-1")
    return None


class SecurityMiddleware:
    """Pure ASGI (no BaseHTTPMiddleware: it would break SSE streaming and disconnects)."""

    def __init__(self, app: ASGIApp, *, extra_hosts: Iterable[str] | None = None) -> None:
        self.app = app
        self.allowed = allowed_hosts(extra_hosts)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "websocket":  # the API has no websockets
            await send({"type": "websocket.close", "code": 1008})
            return
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        host = _header(scope, b"host")
        if not host_allowed(host, self.allowed):
            log.warning("Rejected request with Host %r", host)
            await self._deny(send, "host_not_allowed")
            return
        origin = _header(scope, b"origin")
        if origin is not None and not self._origin_ok(origin, host or "", scope["path"]):
            log.warning("Rejected request with Origin %r for %r", origin, scope["path"])
            await self._deny(send, "origin_not_allowed")
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                present = {bytes(k).lower() for k, _ in headers}
                headers.extend(h for h in SECURITY_HEADERS if h[0] not in present)
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_with_headers)

    def _origin_ok(self, origin: str, host: str, path: str) -> bool:
        """Extensions only talk to the API: they have no business reading the UI pages."""
        if is_extension_origin(origin) and not is_api_path(path):
            return False
        return origin_allowed(origin, host, self.allowed)

    @staticmethod
    async def _deny(send: Send, detail: str) -> None:
        body = json.dumps({"detail": detail}).encode()
        headers = [
            (b"content-type", b"application/json"),
            (b"content-length", str(len(body)).encode()),
            *SECURITY_HEADERS,
        ]
        await send({"type": "http.response.start", "status": 403, "headers": headers})
        await send({"type": "http.response.body", "body": body})


class ApiCORSMiddleware:
    """Starlette's CORS handling (extension origins only), applied to ``/api`` paths only."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self.cors = CORSMiddleware(
            app,
            allow_origin_regex=EXTENSION_ORIGIN_REGEX,
            allow_methods=["GET", "POST", "PUT", "DELETE"],
            allow_headers=[TOKEN_HEADER, "Content-Type"],
            allow_credentials=False,
            max_age=600,
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and is_api_path(scope["path"]):
            await self.cors(scope, receive, send)
            return
        await self.app(scope, receive, send)
