# UI design system

Direction: **dark OLED media app**. Calm near-black surfaces, one hot pink brand colour,
per-kind accent colours so a library of mixed media scans at a glance. Content
(thumbnails, covers) carries the colour; chrome stays quiet. Fully local: fonts are
self-hosted via `@fontsource-variable`, no CDN, no Google Fonts.

## Tokens (Tailwind 4 `@theme` in `web/src/index.css`; components use tokens only, never raw hex)

| Token | Value | Use |
|---|---|---|
| `--color-bg` | `#0A0A10` | page |
| `--color-surface` | `#12121B` | cards, sidebar |
| `--color-surface-2` | `#1A1A26` | inputs, hover, nested |
| `--color-surface-3` | `#242433` | pressed / selected |
| `--color-border` | `rgb(255 255 255 / 0.08)` | hairlines |
| `--color-border-strong` | `rgb(255 255 255 / 0.16)` | focus-adjacent, dividers |
| `--color-fg` | `#F4F4F7` | primary text |
| `--color-fg-muted` | `#A1A1B5` | secondary text (≥ 4.5:1 on bg) |
| `--color-fg-subtle` | `#8A8AA0` | tertiary, ≥ 4.5:1 on surface only for ≥14px medium |
| `--color-primary` | `#EC4899` | brand, primary buttons, progress |
| `--color-primary-hover` | `#F472B6` | |
| `--color-on-primary` | `#0A0A10` | text on primary (contrast 6.1:1) |
| `--color-accent` | `#3B82F6` | links, info |
| `--color-success` | `#22C55E` | completed |
| `--color-warning` | `#F59E0B` | skipped, truncated |
| `--color-danger` | `#EF4444` | failed, delete |
| `--color-kind-video` | `#EC4899` | video badge |
| `--color-kind-music` | `#22C55E` | music badge |
| `--color-kind-audio` | `#F59E0B` | audio badge |
| `--color-kind-image` | `#38BDF8` | image badge |
| `--color-kind-file` | `#A1A1B5` | file badge |
| `--color-ring` | `#F472B6` | focus ring (2px + 2px offset) |

Brand gradient (logo, empty states only): `linear-gradient(135deg, #EC4899, #8B5CF6)`.

Radius: `--radius-sm 8px`, `--radius-md 12px`, `--radius-lg 16px`, `--radius-xl 24px`.
Shadow: almost none; elevation by surface step + 1px border.

## Typography

- Display / headings / big numbers: **Space Grotesk Variable** (600–700, tracking -0.02em).
- Body / UI: **Inter Variable** (400/500/600), base 16px, line-height 1.5, tabular numbers
  (`font-variant-numeric: tabular-nums`) for sizes, speeds, ETAs and progress.
- Scale: 12 (labels, uppercase +0.06em) · 14 (secondary) · 16 (body) · 20 · 24 · 32 · 44 (hero).

## Icons

`lucide-react` only, 20px in UI chrome (16px in dense rows), stroke 1.75. No emoji as icons.
Icon-only buttons always have `aria-label` and a tooltip (`title`).

## Layout

- Desktop (≥1024px): left sidebar 240px (logo, nav: Descargar / Cola (badge with active
  count) / Biblioteca / Ajustes, engine status dot at the bottom) + content max-width 1200px.
- Tablet/mobile: top bar with logo + bottom tab bar (4 items, 56px, safe-area padding).
- Spacing scale: 4, 8, 12, 16, 24, 32, 48, 64.
- Breakpoints checked: 375, 768, 1024, 1440. No horizontal scroll.

## Screens

1. **Descargar (`/`)** — hero: "Pega un enlace. Descarga en la mejor calidad." Big URL
   textarea (accepts several links, one per line; paste anywhere on the page focuses it;
   drag-and-drop of links), platform chip auto-detected per link as you type
   (YouTube, Spotify, TikTok…). Preset segmented control: **Automático · Vídeo máxima
   calidad · Vídeo compatible (MP4) · Audio original · MP3 320**. "Opciones" disclosure:
   max resolution, subtitles, SponsorBlock. Primary button "Descargar". For a single link a
   preview card appears after `POST /api/inspect` (debounced 600ms): thumbnail, title,
   uploader/artist, duration, "Playlist · 42 elementos", truncated warning, available
   qualities. Below: "Recientes" (last 5 jobs) and a row of supported-site logos as text chips.
2. **Cola (`/queue`)** — tabs Activas / Terminadas / Todas; each job row: thumbnail 64×36,
   title, platform chip, preset label, status pill, progress bar (primary), speed · size ·
   ETA, actions (cancel / retry / remove). Collections render as an expandable group
   ("Álbum · 12/18") whose children load via `?parent_id=`. Failed rows show the
   translated `error_code` text and a hint (e.g. bot_check → "Activa las cookies del
   navegador en Ajustes"). "Limpiar terminadas" button. Live via SSE.
3. **Biblioteca (`/library`)** — filter chips Todo / Vídeos / Música / Audio / Imágenes /
   Archivos with counts (facets), platform select, search box (debounced), sort select,
   grid ↔ list toggle. Grid cards: 16:9 thumbnail (square cover for music), title, sub
   line (artist · album or channel), duration, kind badge. Click → detail drawer (right,
   full-screen on mobile) with `<video>`/`<audio>` player streaming
   `/api/library/{id}/file?token=`, metadata table (incl. matched YouTube Music URL for
   music), "Mostrar en carpeta", "Descargar archivo", "Eliminar" (confirm dialog: remove
   from library / also move file to Trash). Infinite scroll or "Cargar más".
4. **Ajustes (`/settings`)** — sections: Carpeta de descargas (path input + writable
   check), Calidad (default preset, max resolution, container, music format), Música
   (lyrics, .m3u8 playlists, skip existing), Extras (subtitles + languages, SponsorBlock),
   Cookies del navegador (select + explanation: needed when YouTube asks to confirm you're
   not a bot, for age-restricted or Premium-quality content; cookies never leave your
   machine), Organización (path templates with live example), Rendimiento (concurrency),
   Idioma, **Extensión** (token with copy button + show/hide, install steps for Chrome and
   Firefox), **Sistema** (versions of Downloady, yt-dlp (with "latest" hint), ffmpeg, Deno,
   gallery-dl; red state + install command if ffmpeg missing). Save bar sticky at bottom
   when dirty.

## States & feedback

- Every async action shows a pending state within 100ms (button spinner, disabled).
- Toasts (bottom-right, `aria-live="polite"`) for "Añadido a la cola", errors, saved.
- Empty states: illustrative brand-gradient icon + one sentence + action.
- Skeletons for library grid and preview card (reserve space; CLS < 0.1).
- Connection lost (SSE error / health fails): banner "No hay conexión con Downloady" with retry.

## Motion

150–250ms ease-out for hover/press/drawer; progress bar width transitions 300ms linear;
list items fade/slide 8px on enter. All non-essential motion disabled under
`prefers-reduced-motion: reduce`.

## Accessibility

Contrast ≥ 4.5:1 for text, visible focus ring on every interactive element, full keyboard
navigation (drawer traps focus, Esc closes), `aria-label` on icon buttons, progress bars
with `role="progressbar"` + `aria-valuenow`, touch targets ≥ 44×44 on mobile, `lang`
attribute follows the UI language.

## i18n

Spanish (es-ES) is the primary language; English fallback. Language = setting `language`
(`auto` → `navigator.language`). All strings live in `web/src/i18n/{es,en}.ts`; `es` is the
source of truth and `en` must have the same keys (type-checked).
