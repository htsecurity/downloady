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

<!-- SCREENSHOTS -->

## Why Downloady

- **Everything in one place.** YouTube, YouTube Music, Spotify, Deezer, Apple Music, SoundCloud, Bandcamp,
  TikTok, Instagram, X, Reddit, Vimeo, Twitch, Dailymotion, archive.org and
  [1800+ more sites](https://github.com/yt-dlp/yt-dlp/blob/master/supportedsites.md).
  It handles single items, playlists, albums and channels, plus image galleries and plain file links.
- **Best quality, untouched.** By default Downloady never re-encodes anything. It takes the best
  video and the best audio stream as they are (4K/8K, HDR, 60 fps, Opus/AAC) and merges them losslessly.
  If you want maximum compatibility, MP4 (H.264) and MP3 320 are one click away.
- **Organised for you.** `Music/Artist/Album/01 - Title.opus` and `Videos/youtube/Channel/Title [id].mkv`.
  Tags, covers, lyrics and chapters are embedded. Playlists also get `.m3u8` files, and duplicates are skipped.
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

   Your browser opens at <http://127.0.0.1:9797>. In Chrome or Edge you can also install it as an
   app: **⋮ → Cast, save and share → Install page as app**.

The JavaScript runtime that YouTube now requires (Deno) is installed automatically with Downloady.

### Docker (home server / NAS)

```bash
git clone https://github.com/htsecurity/downloady && cd downloady
docker compose up -d
```

Files land in `./downloads`. Run `docker compose exec downloady downloady token` to get the
extension pairing token.

## Browser extension

The extension is in [`extension/`](extension). It works in Chrome, Edge, Brave and Firefox. It only
sends the URL you choose to your own Downloady on `127.0.0.1`. Nothing else leaves your browser.

**Chrome / Edge / Brave:** open `chrome://extensions`, enable **Developer mode**, click **Load unpacked**,
and select the `extension` folder.
**Firefox:** open `about:debugging#/runtime/this-firefox`, click **Load Temporary Add-on**, and pick
`extension/manifest.json`.

To pair it, open Downloady once at <http://127.0.0.1:9797>. The extension connects by itself. You can also
paste the token from **Settings → Extension** into the extension's options page.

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

So audio quality is YouTube Music's, not Spotify's. That usually means Opus ~160 kbps, or AAC 256 kbps if you
enable browser cookies from a YouTube Premium account. No API keys or Spotify account are needed. Spotify only
publishes the first **100 tracks** of a playlist without logging in. When a playlist is longer, Downloady marks
it as **truncated** and tells you.

## Settings worth knowing

- **Browser cookies.** If YouTube says *"Sign in to confirm you're not a bot"* (common on VPNs), or a video is
  age-restricted or members-only, pick your browser in **Settings → Browser cookies**. yt-dlp reads the cookies
  locally, and they never leave your machine.
- **Folder layout.** Edit the templates (`{artist}`, `{album}`, `{title}`, `{uploader}`, `{platform}`, ...).
  You see a live example as you type.
- **Subtitles, SponsorBlock, maximum resolution and parallel downloads** are all in Settings.

## Development

```bash
uv sync                      # Python deps (incl. dev tools)
pnpm install                 # web UI + extension tooling
uv run downloady serve       # API + built UI on :9797
pnpm --filter downloady-web dev   # UI with hot reload on :5173 (proxies /api)
```

Checks: `uv run ruff check . && uv run mypy && uv run pytest` and `pnpm check`.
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

## License

[MIT](LICENSE). Dependencies keep their own licences.
