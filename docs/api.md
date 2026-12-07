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
   Extension origins are only accepted on `/api` paths: a request to any other path
   (the UI pages, `/assets/*`) with an extension `Origin` is refused.
   Otherwise `403 {"detail": "origin_not_allowed"}`.
3. **Token.** Every `/api/*` route except `GET /api/health` needs the pairing token:
   - header `X-Downloady-Token: <token>` (all methods, every route), or
   - query `?token=<token>`, **only** for `GET` on `/api/library/{id}/file`,
     `/api/library/{id}/thumbnail` and `/api/events` (where a header cannot be set:
     `<video src>`, `<img src>`, download links and `EventSource`). Everywhere else a
     query token is ignored. These routes do not answer `HEAD` (`405 Method Not Allowed`).
   Missing/wrong token → `401 {"detail": "invalid_token"}`. Compare in constant time.
4. **No wildcard CORS.** CORS headers are only sent to browser-extension origins, and
   only on `/api` paths.
5. The token is created on first run (32 random bytes, url-safe base64) and stored in
   `<config dir>/token` with mode 0600, or taken from `DOWNLOADY_TOKEN`. A
   `DOWNLOADY_TOKEN` is stripped of surrounding whitespace and must then be 16 to 512
   characters of printable ASCII without spaces (`0x21`–`0x7E`), the same rule the web
   UI and the extension apply; otherwise `downloady serve` exits with an error and
   `downloady token` prints one instead of a token (the value is never printed).
   A blank `DOWNLOADY_TOKEN` counts as unset.
6. **The server never sends the token in a response.** Reaching the port (another user
   on the machine, a LAN device in Docker/NAS mode, any browser extension) must not be
   enough to learn it. The token reaches the web UI from a link or from the connect screen:
   - `downloady serve` / `downloady` prints and opens `http://127.0.0.1:<port>/#token=<token>`
     only after its own server has bound the port; if the bind fails (the port is taken)
     it prints and opens nothing. The fragment is never sent to the server or in a
     `Referer`; the UI stores the token in `localStorage` and removes the fragment from
     the address bar. A link's token is checked with `GET /api/jobs?limit=1` before it
     replaces a token the UI already holds; if the server refuses it, the UI keeps the
     stored token and says the link's code was not valid. A link pasted into an open tab
     works too. The link does put the token in the browser's history and, on Linux,
     briefly in the browser's command line; both only matter to someone who can already
     read your files or processes, which is accepted for a loopback-only app.
   - When `downloady` (no command) finds a server already answering on the port, it
     opens and prints the plain `http://127.0.0.1:<port>/` without the token: that check
     is unauthenticated, so whatever answers never gets the token from the link. A
     browser that is not connected yet shows the connect screen; paste the code from
     `downloady token`. Limit: a browser that was connected before keeps the token in
     `localStorage` for that origin, so if another program had taken the port, its page
     could read it there. Only something already running as you on this machine can
     take a loopback port, which is accepted.
   - The user pastes it on the UI's connect screen (from `downloady token`, or
     `docker compose exec downloady downloady token`). The UI checks it with
     `GET /api/jobs?limit=1` before saving it.
   On a `401` the UI forgets the token it sent, unless another tab has meanwhile saved a
   newer one (it switches to that), and shows the connect screen again.
   Once the UI holds a token the server accepted, it adds
   `<meta name="downloady-token" content="…">` to its own document at runtime. The
   extension's content script (it runs on `http://127.0.0.1/*` and `http://localhost/*`
   pages) keeps watching `<head>`: a code pasted late still pairs, and a new code after
   a `401` in the same tab is sent again. It hands the code to the background, which accepts it only from the configured Downloady origin
   and verifies it against the server before saving it. Users can also paste the token from **Settings → Browser extension**
   into the extension's options.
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
Auth with `?token=` (or the header). Content-Type `text/event-stream`. Events:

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
### `DELETE /api/library/{id}?delete_file=true|false` → `204` | `404` | `409 {"detail": "trash_failed"}`
Removes the record. With `delete_file=true` the file is moved to the OS trash (never
hard-deleted) and now-empty folders under the download folder are removed, unless
another library item points at the same file: then only this record is removed and the
file stays. For both values of `delete_file`, the item's thumbnail in the app's own
thumbnails folder is deleted unless another item uses it. If the trash fails the record
is kept and the response is `409 trash_failed`.

### `GET /api/settings` → `200 Settings`
### `PUT /api/settings` body `Settings` → `200 Settings` (validated; the download folder is created if missing; `422` if it cannot be created or written)

### `GET /api/system` → `200 SystemInfo`

## Static UI

Every non-`/api` GET returns the built single-page app from `src/downloady/static/`:
real files (`/assets/*`, icons, `manifest.webmanifest`) as-is, anything else → `index.html`
unchanged (`Cache-Control: no-store` for `index.html`). No static response contains the
token. Requests with a browser-extension `Origin` get `403` here (see the security model).
Routes used by the UI: `/` (download), `/queue`, `/library`, `/settings`.
