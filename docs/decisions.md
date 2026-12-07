# Decisions log

One line per non-obvious decision, newest last.

- 2026-12-07 — Stack: one Python package (FastAPI + CLI + engines) with a Vite/React static UI bundled in the wheel, instead of the usual Next.js default: the engines (yt-dlp, ytmusicapi, mutagen, gallery-dl) are Python, and `uv tool install` / `pipx` gives users one command with no Node at runtime.
- 2026-12-07 — Built UI (`src/downloady/static/`) is committed so `uv tool install git+https://github.com/htsecurity/downloady` works without Node; CI rebuilds it and fails if it differs.
- 2026-12-07 — yt-dlp is installed with the `default,deno,curl-cffi` extras: since 2025.11 YouTube needs a JS runtime (EJS) for full quality, and the `deno` PyPI package makes that zero-setup. No upper bound on yt-dlp.
- 2026-12-07 — spotDL is not used: Spotify's Feb 2026 developer-mode changes broke it (Premium-only apps, playlist items only for owned playlists). Spotify metadata comes from the public embed page (`open.spotify.com/embed/...`, no keys); audio is matched on YouTube Music.
- 2026-12-07 — Spotify embed exposes at most 100 playlist tracks; jobs are flagged `truncated` and the UI says so (no silent cap).
- 2026-12-07 — Deezer (public API, no key) and Apple Music (iTunes lookup API, no key) are supported the same way as Spotify; Tidal/Amazon need accounts and are out of scope.
- 2026-12-07 — Default never re-encodes: `video_best` merges original streams (MP4 when the codecs fit, else MKV), `audio_best` keeps Opus/M4A. MP3 and H.264 are opt-in presets.
- 2026-12-07 — Security: bind 127.0.0.1, Host allowlist (anti DNS-rebinding), Origin check, pairing token required on the API (header; query only for GET media/SSE), CORS only for extension origins, presets only (no raw yt-dlp options), files addressed by id, deletes go to the OS trash.
- 2026-12-07 — Port 9797 (8765 collides with AnkiConnect).
- 2026-12-07 — Licence MIT. Dependencies keep their own licences (mutagen and gallery-dl are GPL-2.0+; they are installed separately by pip/uv, not vendored).
- 2026-12-07 — Tests and README only use freely licensed media (Blender open movies, archive.org public-domain items); no commercial tracks in the repo (cf. the 2020 youtube-dl takedown).
- 2026-12-07 — TypeScript pinned to ~6.0 because typescript-eslint 8.x does not support TS 7 yet.
- 2026-12-07 — Extension is plain ES modules + JSDoc checked by `tsc --checkJs` (strict), so "Load unpacked" works straight from the repo with no build step. Chrome + Firefox from one manifest (`service_worker` + `scripts`).
- 2026-12-07 — "App" = the local web UI installable as a PWA (manifest + icons) plus the CLI `downloady`, which starts the server and opens the browser. No Electron/Tauri: keeps installs small and cross-platform.
- 2026-12-07 — yt-dlp params are applied before the second (download) pass by rebuilding the format selector/postprocessors, and the info dict is passed through `sanitize_info(remove_private_keys=True)` before `process_ie_result` (otherwise stale `requested_formats` leak into the download).
- 2026-12-07 — `video_best` merges as `mp4/mkv` and remuxes single-file WebM/FLV to MKV (stream copy) so cover embedding never fails; `audio_best` maps WAV/AIFF sources to lossless FLAC for the same reason. `video_compat` mirrors yt-dlp's `-t mp4` plus a hard height cap.
- 2026-12-07 — Unique names instead of overwriting: `Title (2).ext`. Partial `.part` files are kept on failure (resume) and removed on cancel.
- 2026-12-07 — Archive.org-style inline collection entries keep the collection URL and are picked by media id at download time; dedupe is always `(platform, media_id, audio|video)`.
- 2026-12-07 — Music matcher thresholds: songs 70, videos 78, version-word penalty 40, reject when duration differs by > 30 s or > 15 %. Spotify's anonymous embed access token is never used (no Web API).
- 2026-12-07 — MP3 rule (one rule for every engine): explicit `audio_mp3` → MP3, explicit `audio_best` → original; `auto` (and video presets on music services) follow `Settings.music_format`.
- 2026-12-07 — `CreateJobsRequest.preset` is optional; omitted means `Settings.default_preset`. Children of a collection are listed in entry order.
- 2026-12-07 — New setting `cookies_file` (Netscape cookies.txt), preferred over browser cookies. macOS privacy protection (TCC) blocks reading browser cookie stores from many processes, so a file is the reliable path. Downloady never writes the file back (yt-dlp's non-atomic save could corrupt it with parallel jobs; gallery-dl gets `cookies-update=false`).
- 2026-12-07 — gallery-dl runs as a subprocess with `--config-ignore` (the user's own gallery-dl config is not applied) so behaviour is predictable.
- 2026-12-07 — Extension: no `alarms`/`notifications` permissions; feedback is a short badge flash. Pairing accepts a token only from the configured server origin after `/api/health` and an authenticated `/api/jobs` check.
- 2026-12-07 — Docker: two-stage build (uv builds `/opt/venv`; runtime is python:3.13-slim + ffmpeg, non-root, UID/GID build args).
- 2026-12-07 — `.m3u8` files are written for video and audio collections too, not only music: a YouTube playlist lands in `Videos/<platform>/<channel>/`, so the playlist file is what keeps its order (the README already promised this).
- 2026-12-07 — The uploader field skips e-mail addresses (archive.org exposes the uploader's e-mail) and falls back to channel/creator, so no e-mail ends up as a folder name.
- 2026-12-07 — yt-dlp results with no video/audio format (a PDF, a picture on Wikimedia Commons, an unknown direct link) are rejected at inspect so the router falls back; gallery-dl's catch-all `directlink` extractor is skipped so plain file links reach the direct engine, which sorts them into Videos/Music/Images/Files by content type.
- 2026-12-07 — Defence in depth on settings: the download folder may not be hidden, inside the app's config/data folders, the Python install or ~/Library, and templates may not create hidden folders (a token holder could otherwise drop files into .ssh, LaunchAgents or site-packages).
