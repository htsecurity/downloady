"""The built single-page UI (``src/downloady/static``), with the token meta tag injected."""

from __future__ import annotations

import html
import re
from pathlib import Path, PurePosixPath

from fastapi import APIRouter, HTTPException, status
from fastapi.responses import FileResponse, HTMLResponse, Response

from downloady.api.deps import State

router = APIRouter()

IMMUTABLE = "public, max-age=31536000, immutable"
_HEAD_CLOSE = re.compile(r"</head\s*>", re.IGNORECASE)
_STATIC_TYPES = {
    ".webmanifest": "application/manifest+json",
    ".js": "text/javascript",
    ".mjs": "text/javascript",
    ".css": "text/css",
    ".svg": "image/svg+xml",
    ".woff2": "font/woff2",
    ".ico": "image/x-icon",
}

NOT_BUILT_PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Downloady</title>
<style>
body{font-family:system-ui,sans-serif;max-width:40rem;margin:4rem auto;padding:0 1rem;
color:#1f2328;background:#fafafa;line-height:1.5}
code{background:#eee;padding:.1rem .3rem;border-radius:4px}
</style>
</head>
<body>
<h1>Downloady is running</h1>
<p>The web interface has not been built yet. From the repository run
<code>pnpm install</code> and <code>pnpm build:web</code>, then reload this page.</p>
<p>La interfaz web aún no está compilada: ejecuta <code>pnpm build:web</code> y recarga.</p>
<p>The API is available under <code>/api</code> (see <code>docs/api.md</code>).</p>
</body>
</html>
"""


def token_meta(token: str) -> str:
    return f'<meta name="downloady-token" content="{html.escape(token, quote=True)}">'


def inject_token(page: str, token: str) -> str:
    """Insert the token meta tag right before ``</head>`` (or at the top)."""
    meta = token_meta(token)
    match = _HEAD_CLOSE.search(page)
    if match is None:
        return meta + "\n" + page
    return f"{page[: match.start()]}{meta}\n{page[match.start() :]}"


def resolve_static(root: Path, raw: str) -> Path | None:
    """A real file strictly inside ``root``; None for anything suspicious."""
    if not raw or "\x00" in raw or "\\" in raw or ":" in raw:
        return None
    rel = PurePosixPath(raw)
    if rel.is_absolute() or any(
        part in {"", ".", ".."} or part.startswith(".") for part in rel.parts
    ):
        return None
    base = root.resolve()
    candidate = (base / rel).resolve()
    if not candidate.is_relative_to(base) or not candidate.is_file():
        return None
    return candidate


def _index_response(state: State) -> HTMLResponse:
    index = state.static_dir / "index.html"
    try:
        page = index.read_text(encoding="utf-8")
    except OSError:
        page = NOT_BUILT_PAGE
    return HTMLResponse(inject_token(page, state.token), headers={"Cache-Control": "no-store"})


@router.get("/{full_path:path}", include_in_schema=False)
async def spa(full_path: str, state: State) -> Response:
    if full_path == "api" or full_path.startswith("api/"):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not_found")
    file = resolve_static(state.static_dir, full_path)
    if file is None and full_path.startswith("assets/"):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not_found")
    if file is None or file.name == "index.html":
        return _index_response(state)
    headers = {"Cache-Control": IMMUTABLE if full_path.startswith("assets/") else "no-cache"}
    media_type = _STATIC_TYPES.get(file.suffix.lower())
    return FileResponse(file, media_type=media_type, headers=headers)
