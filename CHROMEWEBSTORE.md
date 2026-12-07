# Chrome Web Store Listing — Downloady

> Last Updated: 2026-12-07

This file is the single source of truth for the Chrome Web Store (and Firefox Add-ons)
listing of the Downloady browser extension in `extension/`. Copy-paste from here into the
Developer Dashboard. Store copy is in Spanish (primary) and English.

## Store Listing

**Extension Name** [REQUIRED]
Downloady

**Short Description** [REQUIRED]
- es: Envía vídeos y música de YouTube, Spotify y más de 1800 sitios a tu Downloady local para descargarlos en la mejor calidad.
- en: Send videos and music from YouTube, Spotify and 1800+ sites to your local Downloady to download them at the best quality.

(Both are the `extDescription` message in `extension/_locales/*/messages.json`, under 132 characters.)

**Detailed Description** [REQUIRED]

es:

```
Downloady es un descargador gratuito y de código abierto que se ejecuta en tu propio ordenador. Esta extensión es su botón en el navegador: envía la página o el enlace que estás viendo a tu Downloady local con un clic.

Qué puedes hacer:
- Descargar la página actual en el modo que elijas: Automático, Vídeo (máxima calidad), Audio original o MP3 320.
- Clic derecho sobre un enlace, un vídeo, un audio, una imagen o la propia página → «Descargar con Downloady».
- Atajo de teclado Alt+Mayús+D para descargar la pestaña actual en modo Automático.
- Ver el progreso de tus últimas descargas sin salir de la página.
- Abrir tu biblioteca de Downloady (vídeos, música y más, ordenados en carpetas).

Cómo empezar:
1. Instala Downloady en tu ordenador (https://github.com/htsecurity/downloady) y ejecútalo.
2. Pulsa el icono de la extensión y luego «Conectar». Se abrirá Downloady: si ya lo usas en este navegador, la extensión se vinculará sola; si no, pega en su pantalla de conexión el código que muestra `downloady token`.
3. Ve a cualquier vídeo o canción y pulsa un modo de descarga.

Privacidad: la extensión solo habla con Downloady en tu propio ordenador (127.0.0.1 o localhost). No recoge datos, no tiene analítica y no envía nada a terceros. La descarga la hace Downloady en tu equipo; la extensión solo le pasa el enlace.

Downloady no elude ningún DRM. Descarga solo contenido que tengas derecho a guardar.

Código fuente, ayuda y avisos de errores: https://github.com/htsecurity/downloady
```

en:

```
Downloady is a free, open-source downloader that runs on your own computer. This extension is its button in the browser: it sends the page or link you are looking at to your local Downloady with one click.

What you can do:
- Download the current page in the mode you choose: Automatic, Video (best quality), Original audio or MP3 320.
- Right-click a link, video, audio, image or the page itself → "Download with Downloady".
- Press Alt+Shift+D to download the current tab in Automatic mode.
- See the progress of your latest downloads without leaving the page.
- Open your Downloady library (videos, music and more, organised in folders).

Getting started:
1. Install Downloady on your computer (https://github.com/htsecurity/downloady) and start it.
2. Click the extension icon, then "Connect". Downloady opens: if you already use it in this browser, the extension pairs by itself; otherwise paste the code shown by `downloady token` on its connect screen.
3. Go to any video or song and pick a download mode.

Privacy: the extension only talks to Downloady on your own computer (127.0.0.1 or localhost). It collects no data, has no analytics and sends nothing to third parties. Downloady does the download on your machine; the extension only hands it the link.

Downloady never circumvents DRM. Only download content you have the right to keep.

Source code, help and bug reports: https://github.com/htsecurity/downloady
```

**Category** [REQUIRED]
Productivity

**Single Purpose** [REQUIRED]
Sends the current page or a right-clicked link to the user's locally running Downloady app so it downloads that media.

**Primary Language** [REQUIRED]
Spanish (es). English (en) is also included.

## Graphics & Assets

| Asset | Dimensions | Status | Filename |
|-------|-----------|--------|----------|
| Store Icon [REQUIRED] | 128×128 PNG | ✅ Ready | `extension/icons/icon-128.png` |
| Screenshot 1 [REQUIRED] | 1280×800 or 640×400 | ⬜ Not created | |
| Screenshot 2 [RECOMMENDED] | 1280×800 or 640×400 | ⬜ Not created | |
| Screenshot 3 [RECOMMENDED] | 1280×800 or 640×400 | ⬜ Not created | |
| Screenshot 4 | 1280×800 or 640×400 | ⬜ Not created | |
| Screenshot 5 | 1280×800 or 640×400 | ⬜ Not created | |
| Small Promo Tile [RECOMMENDED] | 440×280 | ⬜ Not created | |
| Marquee Promo Tile | 1400×560 | ⬜ Not created | |

### Screenshot Notes
Use only freely licensed media in screenshots (Blender open movies, archive.org public-domain
items, Creative Commons music), never commercial videos or songs.
1. Popup over a Blender open movie page: "Conectado", the four download modes, a job in progress.
2. Right-click menu on a video link: "Descargar con Downloady" with its modes.
3. The Downloady library (web app) with the downloaded files organised.
4. The unpaired popup with the "Conectar" button (shows how pairing works).
5. The options page (server address, token, "Probar conexión").

## Permissions Justification

| Permission | Type | Justification |
|------------|------|---------------|
| `activeTab` | permissions | When the user clicks the toolbar button or presses the Alt+Shift+D shortcut, the extension reads the address of that one tab so it can send it to the user's local Downloady app for download. No other tab is ever read, and nothing is read without that user action. |
| `contextMenus` | permissions | Adds the "Download with Downloady" right-click menu on links, videos, audio, images and pages, so the user can send exactly the item they clicked to their local Downloady app in the mode they pick. |
| `storage` | permissions | Saves two settings on the device: the address of the user's local Downloady app (default http://127.0.0.1:9797) and the pairing token that app issued, so the user does not have to pair again each time. |
| `http://127.0.0.1/*` | host_permissions | The Downloady app runs on the user's own computer and listens on this loopback address. The extension sends download requests to it and shows download progress from it. Nothing outside the user's computer is contacted. |
| `http://localhost/*` | host_permissions | Same local Downloady app, for users who reach it as "localhost" instead of 127.0.0.1. Only loopback addresses are accepted in the options page. |
| content script on `http://127.0.0.1/*`, `http://localhost/*` | content_scripts | Pairing: when the user opens their local Downloady app in a tab, the script reads the pairing token that app places in its own page, so the extension connects without copy-pasting. It sends nothing when the page is not Downloady, and the extension only accepts the token from the exact Downloady address configured in its options after checking it with that app. It never runs on websites. |

## Privacy & Data Use

### Data Collection

**Does the extension collect user data?** No.

The extension stores the local app address and pairing token in the browser's local
extension storage on the user's device. When the user asks for a download (button,
right-click menu or shortcut), the address of that page or link is sent **only** to the
Downloady app running on the user's own computer (127.0.0.1 / localhost). Nothing is sent
to the developer or to any third party; there is no analytics, telemetry, remote code or
remote configuration.

| Data Type | Collected? | Transmitted Off-Device? | Purpose | Shared with Third Parties? |
|-----------|-----------|------------------------|---------|---------------------------|
| Personally identifiable info | No | No | — | No |
| Health info | No | No | — | No |
| Financial info | No | No | — | No |
| Authentication info | No (the pairing token for the user's own local app stays on the device) | No | — | No |
| Personal communications | No | No | — | No |
| Location | No | No | — | No |
| Web history | No (a page address is passed to the local app only when the user asks to download it) | No | — | No |
| User activity | No | No | — | No |
| Website content | No | No | — | No |

Firefox: the manifest declares `data_collection_permissions: { "required": ["none"] }`.

### Data Use Certification
- [x] Data is NOT sold to third parties
- [x] Data is NOT used for purposes unrelated to the extension's core functionality
- [x] Data is NOT used for creditworthiness or lending purposes

## Privacy Policy

**Privacy Policy URL** [REQUIRED]
https://github.com/htsecurity/downloady/blob/main/docs/privacy.md (source: [`docs/privacy.md`](docs/privacy.md)).

## Distribution

**Visibility**: Public
**Regions**: All regions

## Developer Info

**Publisher Name** [REQUIRED]
htsecurity

**Contact Email** [REQUIRED]
Set in the Developer Dashboard by the account owner at publish time. Use a public address made for the
project, not a personal one. It is deliberately not written in this repository.

**Support URL / Email** [RECOMMENDED]
https://github.com/htsecurity/downloady/issues

**Homepage URL** [RECOMMENDED]
https://github.com/htsecurity/downloady

## Packaging

Upload a ZIP of `extension/` that contains only the runtime files:

```
cd extension
zip -r ../downloady-extension-0.1.0.zip manifest.json background.js shared.css \
  _locales content icons lib options popup -x '.*'
```

(Excludes `node_modules/`, `tests/`, `package.json`, `tsconfig.json`, `eslint.config.js`.)
The same ZIP is meant for addons.mozilla.org. Mozilla's `addons-linter` (the linter behind
`web-ext lint`) reports 0 errors on these files; the only warning is that Firefox ignores
`background.service_worker`, which is intended: Firefox uses `background.scripts` from the
same manifest.

## Version History

| Version | Date | Changes | Status |
|---------|------|---------|--------|
| 0.1.0 | 2026-12-07 | First version: popup with connection state, current page and four download modes, recent jobs with progress; right-click menu; Alt+Shift+D shortcut; automatic pairing with the local app; options page. Spanish and English. | Draft |

## Review Notes

### Known Issues / Limitations
- The extension does nothing on its own: it needs the free Downloady app running on the
  same computer. Reviewers can install it with `uv tool install git+https://github.com/htsecurity/downloady` or run it with Docker (`docker compose up -d --build`), then
  click "Connect" in the popup and paste the code from `downloady token` (or the link Downloady prints)
  on the connect screen; the extension pairs by itself.
- Feedback for right-click and shortcut downloads is a short badge on the toolbar icon
  (✓ green / ! red, with a tooltip), because the extension does not request the
  notifications permission.
- Minimum versions: Chrome 121 (one manifest with both `service_worker` and `scripts`),
  Firefox 140 (`data_collection_permissions`), Firefox for Android 142.

### Rejection History
None yet.
