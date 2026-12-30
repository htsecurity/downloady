<p align="center">
  <img src="brand/logo.svg" width="96" height="96" alt="Downloady logo">
</p>

<h1 align="center">Downloady</h1>

<p align="center">
  <b>Free, local, open-source downloader for YouTube, Spotify and 1800+ sites, at the best quality available.</b><br>
  A library app to keep everything organised, and a browser extension that downloads with one click.
</p>

<p align="center">
  <a href="README.es.md">Leer en español</a> ·
  <a href="#install">Install</a> ·
  <a href="#browser-extension">Extension</a> ·
  <a href="#how-quality-works">Quality</a> ·
  <a href="#faq">FAQ</a>
</p>

<p align="center">
  <img src="docs/screenshots/en/download.webp" width="900" alt="Downloady: a Spotify link pasted, with the track preview and the format choices">
</p>

<table>
  <tr>
    <td><img src="docs/screenshots/en/queue.webp" alt="Queue: an album and a 4K film downloading live, with speed and time left"></td>
    <td><img src="docs/screenshots/en/library.webp" alt="Library: videos, music, a picture and a PDF with filters and search"></td>
  </tr>
  <tr>
    <td><img src="docs/screenshots/en/detail.webp" alt="Details panel playing a 1080p AV1 video in the browser"></td>
    <td><img src="docs/screenshots/en/settings.webp" alt="Settings: quality, music tagging, playlists and extras"></td>
  </tr>
</table>

<p align="center">
  <img src="docs/screenshots/en/phone-download.webp" width="220" alt="Download screen on a phone">
  <img src="docs/screenshots/en/phone-library.webp" width="220" alt="Music library on a phone">
  <img src="docs/screenshots/en/popup.webp" width="260" alt="Browser extension popup sending a Deezer album to Downloady">
</p>

<sub>All media in the screenshots is freely licensed: Blender open movies (CC BY), Kevin MacLeod (CC BY),
Popeye for President (public domain, Internet Archive), a Wikimedia Commons poster and a W3C test PDF.</sub>

## Why Downloady

- **Everything in one place.** YouTube, YouTube Music, Spotify, Deezer, Apple Music, SoundCloud, Bandcamp,
  TikTok, Instagram, X, Reddit, Vimeo, Twitch, Dailymotion, archive.org and
  [1800+ more sites](https://github.com/yt-dlp/yt-dlp/blob/master/supportedsites.md).
  It handles single items, playlists, albums and channels, plus image galleries and plain file links.
- **Best quality, untouched.** By default Downloady never re-encodes anything. It takes the best
  video and the best audio stream as they are (4K/8K, HDR, 60 fps, Opus/AAC) and merges them losslessly.
  If you want maximum compatibility, MP4 (H.264) and MP3 320 are one click away.
- **Organised for you.** `Music/Artist/Album/01 - Title.opus` and `Videos/youtube/Channel/Title [id].mkv`.
  Tags and covers are embedded, plus lyrics and chapters when the source has them. Playlists and albums also
  get `.m3u8` files, and anything already in your library is skipped.
  A searchable library lets you play anything in the browser.
- **Local and private.** It runs on your computer and binds to `127.0.0.1` only. There are no accounts,
  no telemetry, no ads and no cloud. Fonts and the UI are bundled.
- **One-click extension.** Right-click any link, video or page and choose **Download with Downloady**,
  or use the toolbar button or `Alt+Shift+D`.

## Install

You need **Python 3.11+** and **ffmpeg**.

1. Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and ffmpeg:

   | OS | ffmpeg |
   |---|---|
   | macOS | `brew install ffmpeg` |
   | Windows | `winget install Gyan.FFmpeg` |
   | Debian/Ubuntu | `sudo apt install ffmpeg` |

2. Install Downloady:

   ```bash
   uv tool install git+https://github.com/htsecurity/downloady
   ```

3. Run it:

   ```bash
   downloady
   ```

   Your browser opens Downloady with a private link that signs it in (the link is also printed in the
   terminal; run `downloady token` if you ever need the key again). In Chrome or Edge you can also install
   it as an app: **⋮ → Cast, save and share → Install page as app**.

The JavaScript runtime that YouTube now requires (Deno) is installed automatically with Downloady.

### Docker (home server / NAS)

```bash
git clone https://github.com/htsecurity/downloady && cd downloady
mkdir -p downloads data          # create them yourself, or Docker creates them owned by root
docker compose up -d --build
```

Files land in `./downloads`. Open the link from `docker compose logs downloady` (or paste the key from
`docker compose exec downloady downloady token` on the connect screen). The port is published on
`127.0.0.1` only. On Linux, set the `UID`/`GID` build args in `compose.yaml` to your user so the files are
yours. On macOS with Colima, keep the folder inside your home folder (Colima only shares that).

To use it from other devices (NAS), publish the port on the LAN address (for example
`192.168.1.20:9797:9797`), list every name or IP you type in the browser in `DOWNLOADY_ALLOWED_HOSTS`, and
open the logged link with that address instead of `127.0.0.1` (or paste the key). If you change the host
port, change it in the link too.

## Browser extension

The extension is in [`extension/`](extension). It works in Chrome, Edge, Brave and Firefox. It only
sends the URL you choose to your own Downloady on `127.0.0.1`. Nothing else leaves your browser.

**Chrome / Edge / Brave:** open `chrome://extensions`, enable **Developer mode**, click **Load unpacked**,
and select the `extension` folder.
**Firefox:** open `about:debugging#/runtime/this-firefox`, click **Load Temporary Add-on**, and pick
`extension/manifest.json`.

To pair it, open Downloady once in the same browser (from the link `downloady` opens or prints, or by
pasting the key from `downloady token` on its connect screen). The extension connects by itself. You can also paste the key from **Settings → Browser extension** into the extension's
options page.

## Command line

```bash
downloady                          # start the app and open it in the browser
downloady get <url> [<url>...]     # download from the terminal (same engines, same library)
downloady get <url> --preset audio_mp3
downloady doctor                   # check ffmpeg, yt-dlp, Deno, folders
downloady token                    # print the extension pairing token
downloady serve --no-open          # just the server
```

Presets: `auto`, `video_best`, `video_compat`, `audio_best`, `audio_mp3`.

## How quality works

| Preset | What you get |
|---|---|
| **Automatic** (default) | Music sites give the best audio, tagged. Everything else gives the best video. |
| **Video, best quality** | Best video + best audio, original codecs, not re-encoded. MP4 when the codecs fit, otherwise MKV. |
| **Video, compatible (MP4)** | H.264 + AAC up to 1080p. Plays on every TV, phone and editor. |
| **Audio, original** | The best audio stream as published (usually Opus ~160 kbps or AAC), not re-encoded. |
| **MP3 320** | Re-encoded to MP3 320 kbps for old players and car stereos. |

### Spotify, Deezer and Apple Music: how it really works

These services protect their audio with DRM, and **Downloady never circumvents DRM**. Instead, it reads the
public track information (title, artists, album, track number, release date, cover) and finds the same song
on **YouTube Music**, checking artist, title and duration. It downloads that audio and tags it with the
service's metadata and cover. The YouTube Music link it used is stored and shown next to every song, so you
can always check the match.

So audio quality is YouTube Music's, not Spotify's: usually Opus ~130–160 kbps or AAC ~128–160 kbps
(YouTube Premium accounts can get higher-bitrate streams when you give Downloady their cookies). No API keys or Spotify account are needed. Spotify only
publishes the first **100 tracks** of a playlist without logging in. When a playlist is longer, Downloady marks
it as **truncated** and tells you.

## Settings worth knowing

- **Cookies.** If YouTube says *"Sign in to confirm you're not a bot"* (common on VPNs), or a video is
  age-restricted or members-only, open **Settings → Browser cookies** and either pick your browser or give the path of
  a `cookies.txt` file (Netscape format, exported with a cookies.txt browser extension). The file wins over the
  browser and is only ever read, never rewritten. On macOS a file is the reliable option, because the system's
  privacy protection often blocks reading browser cookie stores. Cookies stay on your machine.
- **Folder layout.** Edit the templates (`{artist}`, `{album}`, `{title}`, `{uploader}`, `{platform}`, ...).
  You see a live example as you type.
- **Subtitles, SponsorBlock, maximum resolution and parallel downloads** are all in Settings.

## Tested for real

Besides the automated suites (Python, web UI and extension), every release candidate is run against the real
sites. For 0.1.0, on macOS:

| Link | Result |
|---|---|
| YouTube, Big Buck Bunny 4K (`Video, best quality`) | 3840×2160 AV1 60 fps + audio, 733 MB, not re-encoded |
| YouTube, Caminandes 3 | 1080p AV1 + Opus in MKV, cover embedded, plays in the browser |
| YouTube playlist (20 videos, `Compatible`, max 360p) | 20 × H.264/AAC MP4, playlist `.m3u8` in order |
| YouTube with subtitles on | English and Spanish subtitles embedded |
| Spotify track (Kevin MacLeod) | Matched on YouTube Music, Opus with Spotify tags and a 2000×2000 cover |
| Deezer albums (4–9 tracks) | `Music/Kevin MacLeod/<Album>/01 - Title.opus` + `.m3u8` |
| Deezer single, `MP3 320` | 320 kbps MP3 with cover |
| SoundCloud (CC track) | AAC 160 kbps, the best stream offered |
| Internet Archive film | Best derivative, tagged with the real creator |
| Wikimedia Commons picture, W3C PDF | Sorted into `Images/` and `Files/` |
| Browser extension (Chromium) | Pairs from the app, sends the open page, job completes |
| Docker image (built and run with `compose.yaml`'s mounts) | YouTube video saved to the mounted `downloads/` folder |

Also checked: cancel removes partial files, retry resumes, duplicates are skipped, deleting moves the file to
the system trash, and the UI at 375, 768, 1024 and 1440 px wide in English and Spanish. Not yet run for real:
the Firefox build, Windows and Linux, cookie-protected YouTube videos, and `docker compose` itself (the image
was built and run with plain `docker`).

## Development

```bash
uv sync                      # Python deps (incl. dev tools)
pnpm install                 # web UI + extension tooling
uv run downloady serve       # API + built UI on :9797
pnpm --filter downloady-web dev   # UI with hot reload on :5173 (proxies /api)
```

Checks: `uv run ruff check . && uv run mypy && uv run pytest` and `pnpm -r check`.
Network tests: `uv run pytest -m network`. See [RUN.md](RUN.md), [docs/architecture.md](docs/architecture.md)
and [docs/api.md](docs/api.md).

## FAQ

**Is it legal?** Downloady is a tool, like a web browser or yt-dlp. Use it for content you own, content that is
freely licensed, or content you are allowed to download for personal use, and respect each platform's terms and
your local copyright law. Downloady does not break DRM.

**Why is a download failing?** Open **Queue**: every error has a plain-language explanation. Most failures come
from the site changing its internals. Upgrade the engine with `uv tool upgrade downloady`.

**Does it send my data anywhere?** No. It talks only to the sites you download from (and PyPI, to check whether
a new yt-dlp is out).

## Credits

Built on [yt-dlp](https://github.com/yt-dlp/yt-dlp), [ytmusicapi](https://github.com/sigma67/ytmusicapi),
[gallery-dl](https://github.com/mikf/gallery-dl), [mutagen](https://github.com/quodlibet/mutagen),
[FFmpeg](https://ffmpeg.org), [FastAPI](https://fastapi.tiangolo.com) and [React](https://react.dev).

Made by [htsecurity](https://github.com/htsecurity). You'll find my other apps at [htsecurity.github.io](https://htsecurity.github.io/en/).

## License

[MIT](LICENSE). Dependencies keep their own licences.
