# Architecture

Downloady is one Python package (`downloady`) that contains a local FastAPI server,
a CLI, the download engines and the built web UI, plus a Manifest V3 browser extension
that only sends URLs to the local server.

```
browser extension ──┐                       ┌── engines/ytdlp.py   (yt-dlp: YouTube + 1800 sites)
web UI (static) ────┼─> api/ (FastAPI) ─> jobs.py (JobManager) ─┼── engines/music.py   (Spotify/Deezer/Apple Music -> YouTube Music)
CLI `downloady get` ┘          │              │                 ├── engines/gallery.py (gallery-dl: image posts)
                               │              │                 └── engines/direct.py  (plain file links)
                               └── db.py (SQLite index: jobs + library)   organizer.py (folders, names, m3u)
```

## Principles

- **Best quality, no re-encoding by default.** `video_best` = best video + best audio
  merged as-is (MP4 when the codecs fit, otherwise MKV). `audio_best` keeps the original
  stream (Opus/M4A). Re-encoding only for the opt-in `video_compat` and `audio_mp3`.
- **Honest music matching.** Spotify/Deezer/Apple Music audio is never taken from those
  services (they use DRM; Downloady never circumvents DRM). Their public metadata is
  read, the song is matched on YouTube Music (artist + title + duration), downloaded with
  yt-dlp and tagged with the service's metadata and cover. The match URL is stored and shown.
- **Local and private.** Binds to 127.0.0.1, no telemetry, no external fonts/CDNs in the UI.
- **Organised.** Music/Artist/Album/NN - Title, Videos/Platform/Channel/Title [id], embedded
  tags + cover, an SQLite index for search, dedupe by (platform, media id, audio|video).

## Module ownership and interfaces

| Module | Owner | Public interface |
|---|---|---|
| `models.py` | contract (frozen) | Pydantic models used everywhere |
| `engines/base.py` | contract (frozen) | `Engine` protocol, `DownloadContext`, `ProgressUpdate`, `EngineError`, `JobCancelledError` |
| `sources.py` | engine | `detect_platform(url: str) -> tuple[Platform, str]` (key, human name) and `is_music_service(platform: str) -> bool` |
| `organizer.py` | engine | see below |
| `engines/presets.py` | engine | `build_ytdlp_options(preset, options, settings, *, is_music: bool) -> dict[str, object]` (pure) |
| `engines/ytdlp.py` | engine | `YtDlpEngine` (`name = "ytdlp"`) |
| `engines/music.py` | engine | `MusicEngine` (`name = "music"`) |
| `music/spotify.py`, `music/deezer.py`, `music/applemusic.py` | engine | resolvers: URL -> `TrackMeta` / collection of `TrackMeta` |
| `music/matcher.py` | engine | `find_match(track: TrackMeta) -> MatchResult` (YouTube Music) |
| `music/tagger.py` | engine | `tag_file(path, track, cover_bytes, lyrics) -> None` (mutagen; opus/ogg, m4a, mp3, flac) |
| `engines/gallery.py` | engine | `GalleryEngine` (`name = "gallery"`) |
| `engines/direct.py` | engine | `DirectEngine` (`name = "direct"`) |
| `engines/router.py` | engine | `EngineRouter` (see below) |
| `paths.py`, `settings_store.py`, `db.py`, `security.py`, `events.py`, `jobs.py`, `system.py`, `api/*`, `cli.py` | server | see below |
| `web/` | web UI | built into `src/downloady/static/` |
| `extension/` | extension | MV3, Chrome + Firefox |

### `engines/router.py`

```python
class EngineRouter:
    def __init__(self, engines: Sequence[Engine] | None = None) -> None: ...  # default: all four
    def inspect(self, url: str, settings: Settings) -> InspectResult:
        """music-service URLs -> MusicEngine; otherwise YtDlpEngine; if yt-dlp says the
        URL is unsupported / has no video formats -> GalleryEngine; then DirectEngine
        (HEAD/GET shows a downloadable file). Raises EngineError(UNSUPPORTED_URL) if none."""
    def get(self, name: str) -> Engine: ...  # by InspectResult.engine / Job.engine
```

### `organizer.py`

```python
def sanitize_component(value: str, *, max_len: int = 150) -> str
    # safe on Windows/macOS/Linux: strips / \ : * ? " < > | and control chars,
    # trailing dots/spaces, reserved names (CON, NUL...), collapses whitespace, never "" or "."/".."
def render_template(template: str, fields: Mapping[str, object]) -> Path
    # relative Path; each segment sanitised; missing fields use the documented fallbacks
def build_target(settings: Settings, kind: MediaKind, fields: Mapping[str, object]) -> Path
    # absolute path WITHOUT extension, guaranteed inside settings.download_dir (raises EngineError(DISK) otherwise)
def unique_path(path: Path) -> Path
    # "name.ext" -> "name (2).ext" ... if it already exists
def write_playlist_m3u(settings: Settings, title: str, files: Sequence[str]) -> str | None
    # writes <download_dir>/Playlists/<title>.m3u8 with paths relative to that file; returns its path
```

### Server side (`jobs.py`)

```python
class JobManager:
    def __init__(self, db: Database, settings_store: SettingsStore, router: EngineRouter,
                 events: EventBus, thumbs_dir: Path) -> None
    async def start(self) -> None          # spawns workers, re-queues jobs left queued/running
    async def stop(self) -> None           # cancels running jobs (they stay queued for next start)
    async def create_jobs(self, req: CreateJobsRequest) -> list[Job]
    async def cancel(self, job_id: str) -> Job
    async def retry(self, job_id: str) -> Job
    async def remove(self, job_id: str) -> None
    async def clear_finished(self) -> int
```

Flow for one top-level job:

1. `queued/resolving` → a worker calls `router.inspect(url, settings)` in a thread.
2. Collection → parent becomes `running/waiting_children`, `is_collection=True`, `engine`,
   `title`, `truncated`, `children_total` set; one child job per `InspectResult.entries`
   item (`entry` set, same preset/options/engine). Parent finishes when all children
   finish: `completed` if at least one child completed/skipped, else `failed`. With
   `settings.playlist_m3u`, the parent writes `Playlists/<title>.m3u8` in entry order for its
   music, audio and video items (images and plain files are left out).
3. Single item → dedupe check `(platform, media_id, audio|video)` against the library when
   `skip_existing` (→ `skipped`, linking the existing item), else `engine.download(ctx)` in a
   thread; returned `NewLibraryItem`s are inserted, job → `completed`.
4. `EngineError` → `failed` with `error_code`; `JobCancelledError` → `canceled`; any other
   exception → `failed/unknown` (logged with traceback).

Concurrency: `settings.concurrency` workers. Resolution of a collection parent uses a
worker slot only while inspecting. Progress events are throttled (~4/s per job); the DB is
written on status/phase changes and at most every 2 s while downloading.

## Storage

- Config + token: `platformdirs.user_config_dir("downloady")` (override `DOWNLOADY_CONFIG_DIR`).
- SQLite DB + thumbnails: `platformdirs.user_data_dir("downloady")` (override `DOWNLOADY_DATA_DIR`).
- Default library root: `~/Downloads/Downloady` (override `DOWNLOADY_DOWNLOAD_DIR`).

## Environment variables

| Variable | Default | Meaning |
|---|---|---|
| `DOWNLOADY_HOST` | `127.0.0.1` | bind address (`0.0.0.0` only in Docker / LAN, with `DOWNLOADY_ALLOWED_HOSTS`) |
| `DOWNLOADY_PORT` | `9797` | port |
| `DOWNLOADY_ALLOWED_HOSTS` | – | extra allowed `Host` names, comma separated |
| `DOWNLOADY_TOKEN` | – | fixed pairing token (otherwise generated) |
| `DOWNLOADY_CONFIG_DIR` / `DOWNLOADY_DATA_DIR` / `DOWNLOADY_DOWNLOAD_DIR` | platformdirs | storage locations |
| `DOWNLOADY_NO_REVEAL` | – | `1` disables "show in folder" (headless/Docker) |
