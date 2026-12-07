"""Shared helpers for the music-service resolvers: HTTP client, error mapping, result types.

The resolvers (spotify, deezer, applemusic) only read public, key-less metadata. Every
HTTP or parse failure is turned into an ``EngineError`` with a stable ``ErrorCode``.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

import httpx

from downloady.engines.base import EngineError
from downloady.models import ErrorCode, TrackMeta

log = logging.getLogger("downloady.music")

BROWSER_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/142.0.0.0 Safari/537.36"
)
TIMEOUT_S = 20.0
MAX_COVER_BYTES = 10 * 1024 * 1024
MAX_PAGE_BYTES = 20 * 1024 * 1024

CollectionType = Literal["album", "playlist", "artist"]


@dataclass(frozen=True)
class MusicCollection:
    """An album, playlist or artist top-tracks list read from a music service."""

    source: str  # "spotify" | "deezer" | "apple_music"
    source_id: str
    source_url: str
    collection_type: CollectionType
    title: str
    tracks: tuple[TrackMeta, ...]
    owner: str | None = None  # playlist owner / album artist / artist name
    cover_url: str | None = None
    truncated: bool = False
    warnings: tuple[str, ...] = field(default_factory=tuple)


Resolved = TrackMeta | MusicCollection
ClientFactory = Callable[[], httpx.Client]


def make_client() -> httpx.Client:
    """A short-lived client with a browser User-Agent that follows redirects."""
    return httpx.Client(
        headers={"User-Agent": BROWSER_UA, "Accept-Language": "en-US,en;q=0.8"},
        timeout=TIMEOUT_S,
        follow_redirects=True,
    )


def _status_error(status: int, url: str) -> EngineError:
    if status in (404, 410):
        return EngineError(ErrorCode.UNAVAILABLE, f"Not found ({status}): {url}")
    if status == 429:
        return EngineError(ErrorCode.RATE_LIMITED, f"Rate limited by {httpx.URL(url).host}")
    if status >= 500:
        return EngineError(ErrorCode.NETWORK, f"Server error {status} from {httpx.URL(url).host}")
    return EngineError(ErrorCode.UNKNOWN, f"Unexpected HTTP {status} from {url}")


def get_response(
    client: httpx.Client, url: str, params: Mapping[str, str | int] | None = None
) -> httpx.Response:
    """GET ``url``; transport failures -> NETWORK, HTTP errors -> mapped codes.

    The body is streamed and capped at ``MAX_PAGE_BYTES`` while it arrives, so a huge or
    endless response never gets buffered in memory."""
    too_large = EngineError(ErrorCode.UNKNOWN, f"Response too large from {url}")
    try:
        request = client.build_request("GET", url, params=dict(params) if params else None)
        response = client.send(request, stream=True)
        try:
            if response.status_code >= 400:
                raise _status_error(response.status_code, url)
            declared = response.headers.get("content-length", "")
            if declared.isdigit() and int(declared) > MAX_PAGE_BYTES:
                raise too_large
            body = bytearray()
            for chunk in response.iter_bytes():
                body.extend(chunk)
                if len(body) > MAX_PAGE_BYTES:
                    raise too_large
        finally:
            response.close()
    except httpx.TimeoutException as exc:
        raise EngineError(ErrorCode.NETWORK, f"Timed out reading {url}") from exc
    except httpx.HTTPError as exc:
        raise EngineError(ErrorCode.NETWORK, f"Network error reading {url}: {exc}") from exc
    # ``body`` is already decoded: drop the encoding headers so it is not decoded twice.
    headers = {
        key: value
        for key, value in response.headers.items()
        if key.lower() not in {"content-encoding", "content-length", "transfer-encoding"}
    }
    return httpx.Response(
        response.status_code, headers=headers, content=bytes(body), request=response.request
    )


def get_text(client: httpx.Client, url: str) -> str:
    return get_response(client, url).text


def get_json(client: httpx.Client, url: str, params: Mapping[str, str | int] | None = None) -> Any:
    response = get_response(client, url, params)
    try:
        return response.json()
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise EngineError(ErrorCode.UNKNOWN, f"Invalid JSON from {url}") from exc


def final_url(client: httpx.Client, url: str) -> tuple[str, str]:
    """Follow redirects (short links). Returns ``(final_url, body_text)``."""
    response = get_response(client, url)
    return str(response.url), response.text


def fetch_bytes(url: str, *, max_bytes: int = MAX_COVER_BYTES) -> bytes:
    """Download a small binary (cover art) with a hard size cap."""
    with make_client() as client:
        try:
            with client.stream("GET", url) as response:
                if response.status_code >= 400:
                    raise _status_error(response.status_code, url)
                chunks: list[bytes] = []
                size = 0
                for chunk in response.iter_bytes():
                    size += len(chunk)
                    if size > max_bytes:
                        raise EngineError(ErrorCode.UNKNOWN, f"File larger than {max_bytes} bytes")
                    chunks.append(chunk)
        except httpx.HTTPError as exc:
            raise EngineError(ErrorCode.NETWORK, f"Network error reading {url}: {exc}") from exc
    return b"".join(chunks)


def as_int(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def as_str(value: object) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def ms_to_seconds(value: object) -> float | None:
    if isinstance(value, int | float) and not isinstance(value, bool) and value > 0:
        return round(float(value) / 1000.0, 3)
    return None


def unique_names(names: list[str]) -> list[str]:
    """Drop empty and duplicate names, keeping order."""
    seen: set[str] = set()
    result: list[str] = []
    for name in names:
        clean = name.strip()
        if clean and clean.casefold() not in seen:
            seen.add(clean.casefold())
            result.append(clean)
    return result
