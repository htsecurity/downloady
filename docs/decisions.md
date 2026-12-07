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
