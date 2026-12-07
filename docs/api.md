# Downloady HTTP API (v1)

The server listens on `http://127.0.0.1:9797` by default. All bodies are JSON.
The JSON shapes are exactly the Pydantic models in `src/downloady/models.py`
(snake_case keys, ISO-8601 UTC datetimes, enums as their lower-case string values).

## Security model (applies to every request)

1. **Host allowlist.** The `Host` header must be `127.0.0.1`, `localhost` or `[::1]`
   (any port), or a host listed in `DOWNLOADY_ALLOWED_HOSTS` (comma separated).
   Anything else gets `403 {"detail": "host_not_allowed"}`. This blocks DNS rebinding.
2. **Origin check.** If an `Origin` header is present it must be the server's own
   origin (`http://<allowed host>:<port>`) or a browser-extension origin
   (`chrome-extension://…`, `moz-extension://…`, `safari-web-extension://…`).
   Otherwise `403 {"detail": "origin_not_allowed"}`.
3. **Token.** Every `/api/*` route except `GET /api/health` needs the pairing token:
   - header `X-Downloady-Token: <token>` (all methods), or
   - query `?token=<token>` (**GET only**: used by `<video src>`, `<img src>` and `EventSource`).
   Missing/wrong token → `401 {"detail": "invalid_token"}`. Compare in constant time.
4. **No wildcard CORS.** CORS is only allowed for browser-extension origins.
5. The token is created on first run (32 random bytes, url-safe base64) and stored in
   `<config dir>/token` with mode 0600, or taken from `DOWNLOADY_TOKEN`.
6. The web UI gets the token because the server injects
   `<meta name="downloady-token" content="…">` into `index.html` when it serves it
   (only reachable through an allowed Host). The extension pairs by reading that meta
   tag from a tab on the Downloady UI (content script limited to the Downloady origin),
   or by the user pasting the token from **Settings → Extension**.
7. Clients choose quality only through `preset` + `options`; raw yt-dlp options are
   never accepted. Files are addressed by library item id, never by path.

Errors use FastAPI's shape: `{"detail": "<code or message>"}` with 4xx/5xx status.
Validation errors are `422` with FastAPI's standard `detail` list.

## Endpoints

### `GET /api/health` (no token)
`200 {"app": "downloady", "version": "0.1.0"}`

### `POST /api/inspect`
Body `InspectRequest` `{"url": "https://…"}` → `200 InspectResult`.
Reads metadata only (may take a few seconds). Engine failures →
`422 {"detail": {"code": "<ErrorCode>", "message": "…"}}`.

### `POST /api/jobs`
Body `CreateJobsRequest` `{"urls": ["https://…"], "preset": "auto", "options": {}}`
(`preset` may be omitted or `null`: the user's `Settings.default_preset` is used) →
`201 {"items": [Job, …], "total": n}`. One top-level job per URL, created immediately
with `status: "queued", phase: "resolving"`. Resolution happens in the background; if
the URL is a playlist/album/channel the job becomes a collection parent
(`is_collection: true`) and child jobs (`parent_id` set) are created.

### `GET /api/jobs`
Query: `status=active|finished|all` (default `all`), `parent_id=<id>` (children of a
collection; default: top-level jobs only), `limit` (1–500, default 100), `offset`.
→ `200 JobList`: top-level jobs newest first; children of a collection in entry order.

### `GET /api/jobs/{id}` → `200 Job` | `404`
### `POST /api/jobs/{id}/cancel` → `200 Job` (cancels children too) | `404` | `409` if already finished
### `POST /api/jobs/{id}/retry` → `200 Job` (failed/canceled job, or the failed children of a collection) | `409` otherwise
### `DELETE /api/jobs/{id}` → `204` (removes the record and its children from the queue view; cancels if active; never deletes files)
### `POST /api/jobs/clear` → `200 {"removed": n}` (removes every finished top-level job and its children)

### `GET /api/events` (Server-Sent Events)
Auth with `?token=`. Content-Type `text/event-stream`. Events:

| event | data |
|---|---|
| `job` | a full `Job` (created or changed; progress updates are throttled to ~4/s per job) |
| `job_removed` | `{"id": "…"}` |
| `library` | `{"action": "added" \| "removed" \| "updated", "item": LibraryItem}` |
| `settings` | the full `Settings` after a change |

A comment line `: ping` is sent every 15 s. Clients load `GET /api/jobs` first and then
apply events on top.

### `GET /api/library`
Query: `q` (matches title, artist, album, uploader), `kind` (`video|music|audio|image|file`),
`platform`, `artist`, `album`, `sort=newest|oldest|title|artist|size` (default `newest`),
`limit` (1–500, default 60), `offset` → `200 LibraryList`.

### `GET /api/library/facets` → `200 LibraryFacets`
### `GET /api/library/{id}` → `200 LibraryItem` | `404`
### `GET /api/library/{id}/file` → the media file (`Accept-Ranges`/`Range` supported, correct `Content-Type`), `?download=1` adds `Content-Disposition: attachment` | `404`
### `GET /api/library/{id}/thumbnail` → image | `404`
### `POST /api/library/{id}/reveal` → `204` opens the OS file manager on the file | `409 {"detail": "reveal_unavailable"}` (headless/Docker)
### `DELETE /api/library/{id}?delete_file=true|false` → `204`. With `delete_file=true` the file is moved to the OS trash (never hard-deleted), then the record is removed.

### `GET /api/settings` → `200 Settings`
### `PUT /api/settings` body `Settings` → `200 Settings` (validated; the download folder is created if missing; `422` if it cannot be created or written)

### `GET /api/system` → `200 SystemInfo`

## Static UI

Every non-`/api` GET returns the built single-page app from `src/downloady/static/`:
real files (`/assets/*`, icons, `manifest.webmanifest`) as-is, anything else → `index.html`
with the token meta tag injected (`Cache-Control: no-store` for `index.html`).
Routes used by the UI: `/` (download), `/queue`, `/library`, `/settings`.
