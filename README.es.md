<p align="center">
  <img src="brand/logo.svg" width="96" height="96" alt="Logo de Downloady">
</p>

<h1 align="center">Downloady</h1>

<p align="center">
  <b>Descargador gratuito, local y de código abierto para YouTube, Spotify y más de 1800 webs, en la mejor calidad disponible.</b><br>
  Una biblioteca para tenerlo todo ordenado y una extensión del navegador que descarga con un clic.
</p>

<p align="center">
  <a href="README.md">Read in English</a> ·
  <a href="#instalación">Instalación</a> ·
  <a href="#extensión-del-navegador">Extensión</a> ·
  <a href="#cómo-funciona-la-calidad">Calidad</a> ·
  <a href="#preguntas-frecuentes">FAQ</a>
</p>

<p align="center">
  <img src="docs/screenshots/es/download.webp" width="900" alt="Downloady: un enlace de Spotify pegado, con la vista previa de la canción y los formatos">
</p>

<table>
  <tr>
    <td><img src="docs/screenshots/es/queue.webp" alt="Cola: un álbum y una película 4K descargándose en directo, con velocidad y tiempo restante"></td>
    <td><img src="docs/screenshots/es/library.webp" alt="Biblioteca: vídeos, música, una imagen y un PDF con filtros y búsqueda"></td>
  </tr>
  <tr>
    <td><img src="docs/screenshots/es/detail.webp" alt="Panel de detalles reproduciendo un vídeo AV1 1080p en el navegador"></td>
    <td><img src="docs/screenshots/es/settings.webp" alt="Ajustes: calidad, etiquetas de música, listas y extras"></td>
  </tr>
</table>

<p align="center">
  <img src="docs/screenshots/es/phone-download.webp" width="220" alt="Pantalla de descarga en un móvil">
  <img src="docs/screenshots/es/phone-library.webp" width="220" alt="Biblioteca de música en un móvil">
  <img src="docs/screenshots/es/popup.webp" width="260" alt="Ventana de la extensión enviando un álbum de Deezer a Downloady">
</p>

<sub>Todo el contenido de las capturas tiene licencia libre: películas abiertas de Blender (CC BY), Kevin MacLeod
(CC BY), Popeye for President (dominio público, Internet Archive), un cartel de Wikimedia Commons y un PDF de
prueba del W3C.</sub>

## Por qué Downloady

- **Todo en un sitio.** YouTube, YouTube Music, Spotify, Deezer, Apple Music, SoundCloud, Bandcamp, TikTok,
  Instagram, X, Reddit, Vimeo, Twitch, Dailymotion, archive.org y
  [más de 1800 webs](https://github.com/yt-dlp/yt-dlp/blob/master/supportedsites.md).
  Descarga elementos sueltos, listas, álbumes y canales, además de galerías de imágenes y enlaces directos a archivos.
- **La mejor calidad, sin tocarla.** Por defecto Downloady nunca recodifica. Toma el mejor vídeo y el mejor
  audio tal cual se publicaron (4K/8K, HDR, 60 fps, Opus/AAC) y los une sin pérdidas. Si prefieres máxima
  compatibilidad, tienes MP4 (H.264) y MP3 320 a un clic.
- **Ordenado automáticamente.** `Music/Artista/Álbum/01 - Título.opus` y `Videos/youtube/Canal/Título [id].mkv`.
  Incrusta etiquetas y carátulas, y también letras y capítulos cuando la fuente los tiene. Las listas y los
  álbumes generan además su `.m3u8`, y lo que ya está en tu biblioteca se salta. Desde la biblioteca puedes
  buscar y reproducir todo en el navegador.
- **Local y privado.** Se ejecuta en tu ordenador y solo escucha en `127.0.0.1`. No hay cuentas, telemetría,
  anuncios ni nube. Las fuentes y la interfaz van incluidas.
- **Extensión de un clic.** Haz clic derecho en cualquier enlace, vídeo o página y elige
  **Descargar con Downloady**. También puedes usar el botón de la barra o `Alt+Mayús+D`.

## Instalación

Necesitas **Python 3.11+** y **ffmpeg**.

1. Instala [uv](https://docs.astral.sh/uv/getting-started/installation/) y ffmpeg:

   | Sistema | ffmpeg |
   |---|---|
   | macOS | `brew install ffmpeg` |
   | Windows | `winget install Gyan.FFmpeg` |
   | Debian/Ubuntu | `sudo apt install ffmpeg` |

2. Instala Downloady:

   ```bash
   uv tool install git+https://github.com/htsecurity/downloady
   ```

3. Ábrelo:

   ```bash
   downloady
   ```

   El navegador abre Downloady con un enlace privado que inicia la sesión (el enlace también se muestra en la
   terminal; si alguna vez necesitas la clave otra vez, ejecuta `downloady token`). En Chrome o Edge también
   puedes instalarlo como aplicación: **⋮ → Enviar, guardar y compartir → Instalar página como aplicación**.

El entorno de JavaScript que YouTube exige ahora (Deno) se instala automáticamente con Downloady.

### Docker (servidor en casa / NAS)

```bash
git clone https://github.com/htsecurity/downloady && cd downloady
mkdir -p downloads data          # créalas tú; si no, Docker las crea con dueño root
docker compose up -d --build
```

Los archivos se guardan en `./downloads`. Abre el enlace que aparece en `docker compose logs downloady` (o pega
en la pantalla de conexión la clave que da `docker compose exec downloady downloady token`). El puerto solo se
publica en `127.0.0.1`. En Linux, pon en `compose.yaml` los argumentos `UID`/`GID` de tu usuario para que los
archivos sean tuyos. En macOS con Colima, deja la carpeta dentro de tu carpeta personal (Colima solo comparte esa).

Para usarlo desde otros dispositivos (NAS), publica el puerto en la dirección de la red local (por ejemplo
`192.168.1.20:9797:9797`), añade a `DOWNLOADY_ALLOWED_HOSTS` cada nombre o IP que vayas a escribir en el
navegador y abre el enlace del registro con esa dirección en lugar de `127.0.0.1` (o pega la clave). Si cambias
el puerto del equipo, cámbialo también en el enlace.

## Extensión del navegador

La extensión está en [`extension/`](extension). Funciona en Chrome, Edge, Brave y Firefox. Solo envía la URL
que eliges a tu propio Downloady en `127.0.0.1`. Nada más sale de tu navegador.

**Chrome / Edge / Brave:** abre `chrome://extensions`, activa el **Modo de desarrollador**, pulsa
**Cargar descomprimida** y elige la carpeta `extension`.
**Firefox:** abre `about:debugging#/runtime/this-firefox`, pulsa **Cargar complemento temporal** y elige
`extension/manifest.json`.

Para emparejarla, abre Downloady una vez en el mismo navegador (desde el enlace que abre o muestra
`downloady`, o pegando en su pantalla de conexión la clave de `downloady token`). La extensión se conecta sola. También puedes pegar la clave de **Ajustes → Extensión del
navegador** en la página de opciones de la extensión.

## Línea de comandos

```bash
downloady                          # arranca la app y la abre en el navegador
downloady get <url> [<url>...]     # descarga desde la terminal (mismos motores, misma biblioteca)
downloady get <url> --preset audio_mp3
downloady doctor                   # comprueba ffmpeg, yt-dlp, Deno y las carpetas
downloady token                    # muestra la clave para emparejar la extensión
downloady serve --no-open          # solo el servidor
```

Preajustes: `auto`, `video_best`, `video_compat`, `audio_best`, `audio_mp3`.

## Cómo funciona la calidad

| Preajuste | Qué obtienes |
|---|---|
| **Automático** (por defecto) | En webs de música, el mejor audio con etiquetas. En todo lo demás, el mejor vídeo. |
| **Vídeo máxima calidad** | Mejor vídeo + mejor audio, códecs originales, sin recodificar. MP4 si los códecs caben, si no MKV. |
| **Vídeo compatible (MP4)** | H.264 + AAC hasta 1080p. Se reproduce en cualquier tele, móvil o editor. |
| **Audio original** | El mejor audio tal cual se publicó (normalmente Opus ~160 kbps o AAC), sin recodificar. |
| **MP3 320** | Recodificado a MP3 320 kbps para reproductores antiguos y equipos de coche. |

### Spotify, Deezer y Apple Music: cómo funciona de verdad

Estos servicios protegen su audio con DRM, y **Downloady nunca se salta el DRM**. Lo que hace es leer la
información pública de la canción (título, artistas, álbum, número de pista, fecha y carátula) y buscar la misma
canción en **YouTube Music**, comprobando artista, título y duración. Descarga ese audio y lo etiqueta con los
datos y la carátula del servicio. El enlace de YouTube Music que usó se guarda y se muestra junto a cada canción,
así que siempre puedes comprobar la coincidencia.

Por eso la calidad del audio es la de YouTube Music, no la de Spotify: normalmente Opus ~130–160 kbps o AAC
~128–160 kbps (las cuentas de YouTube Premium pueden obtener más bitrate si le das sus cookies a Downloady). No
hacen falta claves de API ni cuenta de Spotify. Sin iniciar sesión, Spotify solo publica las primeras
**100 canciones** de una lista. Si la lista es más larga, Downloady la marca como **incompleta** y te lo dice.

## Ajustes útiles

- **Cookies.** Si YouTube dice *"Sign in to confirm you're not a bot"* (pasa a menudo con VPN), o un vídeo tiene
  restricción de edad o es solo para miembros, abre **Ajustes → Cookies del navegador** y elige tu navegador o
  escribe la ruta de un archivo `cookies.txt` (formato Netscape, exportado con una extensión de cookies.txt). El
  archivo tiene prioridad sobre el navegador y solo se lee, nunca se reescribe. En macOS el archivo es la opción
  fiable, porque la protección de privacidad del sistema suele impedir leer las cookies del navegador. Las
  cookies no salen de tu equipo.
- **Organización de carpetas.** Edita las plantillas (`{artist}`, `{album}`, `{title}`, `{uploader}`,
  `{platform}`, ...). Ves un ejemplo en directo mientras escribes.
- **Subtítulos, SponsorBlock, resolución máxima y descargas en paralelo** están en Ajustes.

## Probado de verdad

Además de las pruebas automáticas (Python, interfaz web y extensión), cada versión candidata se prueba contra las
webs reales. Para la 0.1.0, en macOS:

| Enlace | Resultado |
|---|---|
| YouTube, Big Buck Bunny 4K (`Vídeo máxima calidad`) | 3840×2160 AV1 60 fps + audio, 733 MB, sin recodificar |
| YouTube, Caminandes 3 | 1080p AV1 + Opus en MKV, carátula incrustada, se reproduce en el navegador |
| Lista de YouTube (20 vídeos, `Compatible`, máx. 360p) | 20 × MP4 H.264/AAC, `.m3u8` de la lista en orden |
| YouTube con subtítulos activados | Subtítulos en inglés y español incrustados |
| Canción de Spotify (Kevin MacLeod) | Encontrada en YouTube Music, Opus con etiquetas de Spotify y carátula de 2000×2000 |
| Álbumes de Deezer (4–9 canciones) | `Music/Kevin MacLeod/<Álbum>/01 - Título.opus` + `.m3u8` |
| Sencillo de Deezer, `MP3 320` | MP3 de 320 kbps con carátula |
| SoundCloud (canción CC) | AAC 160 kbps, el mejor flujo disponible |
| Película del Internet Archive | La mejor versión derivada, etiquetada con el autor real |
| Imagen de Wikimedia Commons, PDF del W3C | Ordenados en `Images/` y `Files/` |
| Extensión del navegador (Chromium) | Se empareja desde la app, envía la página abierta y la descarga termina |
| Imagen de Docker (construida y lanzada con los volúmenes de `compose.yaml`) | Vídeo de YouTube guardado en la carpeta `downloads/` montada |

También comprobado: cancelar borra los archivos parciales, reintentar continúa la descarga, los duplicados se
saltan, borrar manda el archivo a la papelera del sistema, y la interfaz a 375, 768, 1024 y 1440 px de ancho en
inglés y español. Aún sin probar de verdad: la versión de Firefox, Windows y Linux, los vídeos de YouTube que
exigen cookies y `docker compose` en sí (la imagen se construyó y lanzó con `docker` a secas).

## Desarrollo

```bash
uv sync                      # dependencias de Python (con herramientas de desarrollo)
pnpm install                 # interfaz web + herramientas de la extensión
uv run downloady serve       # API + interfaz compilada en :9797
pnpm --filter downloady-web dev   # interfaz con recarga en caliente en :5173 (redirige /api)
```

Comprobaciones: `uv run ruff check . && uv run mypy && uv run pytest` y `pnpm -r check`.
Pruebas de red: `uv run pytest -m network`. Consulta [RUN.md](RUN.md), [docs/architecture.md](docs/architecture.md)
y [docs/api.md](docs/api.md).

## Preguntas frecuentes

**¿Es legal?** Downloady es una herramienta, como un navegador o yt-dlp. Úsalo para contenido que sea tuyo, que
tenga licencia libre o que tengas permiso para descargar para uso personal, y respeta las condiciones de cada
plataforma y la ley de propiedad intelectual de tu país. Downloady no rompe el DRM.

**¿Por qué falla una descarga?** Abre **Cola**: cada error tiene una explicación en lenguaje claro. La mayoría de
fallos vienen de que la web ha cambiado por dentro. Actualiza el motor con `uv tool upgrade downloady`.

**¿Envía mis datos a algún sitio?** No. Solo habla con las webs de las que descargas (y con PyPI, para ver si hay
una versión nueva de yt-dlp).

## Créditos

Hecho sobre [yt-dlp](https://github.com/yt-dlp/yt-dlp), [ytmusicapi](https://github.com/sigma67/ytmusicapi),
[gallery-dl](https://github.com/mikf/gallery-dl), [mutagen](https://github.com/quodlibet/mutagen),
[FFmpeg](https://ffmpeg.org), [FastAPI](https://fastapi.tiangolo.com) y [React](https://react.dev).

Hecho por [htsecurity](https://github.com/htsecurity). Mis otras aplicaciones están en [htsecurity.github.io](https://htsecurity.github.io/).

## Licencia

[MIT](LICENSE). Las dependencias mantienen sus propias licencias.
