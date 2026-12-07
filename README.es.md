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

<!-- SCREENSHOTS -->

## Por qué Downloady

- **Todo en un sitio.** YouTube, YouTube Music, Spotify, Deezer, Apple Music, SoundCloud, Bandcamp, TikTok,
  Instagram, X, Reddit, Vimeo, Twitch, Dailymotion, archive.org y
  [más de 1800 webs](https://github.com/yt-dlp/yt-dlp/blob/master/supportedsites.md).
  Descarga vídeos sueltos, listas, álbumes y canales, además de galerías de imágenes y enlaces directos a archivos.
- **La mejor calidad, sin tocarla.** Por defecto Downloady nunca recodifica. Toma el mejor vídeo y el mejor
  audio tal cual se publicaron (4K/8K, HDR, 60 fps, Opus/AAC) y los une sin pérdidas. Si prefieres máxima
  compatibilidad, tienes MP4 (H.264) y MP3 320 a un clic.
- **Ordenado automáticamente.** Las canciones van a `Music/Artista/Álbum/01 - Título.opus` y los vídeos a
  `Videos/youtube/Canal/Título [id].mkv` (las plantillas se pueden cambiar). Incrusta etiquetas, carátulas, letras y capítulos. Las listas
  generan además su `.m3u8`, y los duplicados se saltan. Desde la biblioteca puedes buscar y reproducir todo
  en el navegador.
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

   Se abre tu navegador en <http://127.0.0.1:9797>. En Chrome o Edge también puedes instalarlo como
   aplicación: **⋮ → Enviar, guardar y compartir → Instalar página como aplicación**.

El motor de JavaScript que ahora exige YouTube (Deno) se instala automáticamente con Downloady.

### Docker (servidor en casa / NAS)

```bash
git clone https://github.com/htsecurity/downloady && cd downloady
docker compose up -d
```

Los archivos se guardan en `./downloads`. Para obtener el token de la extensión, ejecuta
`docker compose exec downloady downloady token`.

## Extensión del navegador

La extensión está en [`extension/`](extension) y funciona en Chrome, Edge, Brave y Firefox. Solo envía la URL
que eliges a tu propio Downloady en `127.0.0.1`. Nada más sale de tu navegador.

**Chrome / Edge / Brave:** abre `chrome://extensions`, activa el **Modo de desarrollador**, pulsa
**Cargar descomprimida** y elige la carpeta `extension`.
**Firefox:** abre `about:debugging#/runtime/this-firefox`, pulsa **Cargar complemento temporal** y elige
`extension/manifest.json`.

Para vincularla, abre Downloady una vez en <http://127.0.0.1:9797> y la extensión se conectará sola. También
puedes pegar el token de **Ajustes → Extensión** en las opciones de la extensión.

## Línea de comandos

```bash
downloady                          # arranca la app y la abre en el navegador
downloady get <url> [<url>...]     # descarga desde la terminal (mismos motores, misma biblioteca)
downloady get <url> --preset audio_mp3
downloady doctor                   # comprueba ffmpeg, yt-dlp, Deno y las carpetas
downloady token                    # muestra el token para vincular la extensión
downloady serve --no-open          # solo el servidor
```

## Cómo funciona la calidad

| Perfil | Qué obtienes |
|---|---|
| **Automático** (por defecto) | En webs de música, el mejor audio con etiquetas. En el resto, el mejor vídeo. |
| **Vídeo, máxima calidad** | Mejor vídeo + mejor audio, con los códecs originales y sin recodificar. MP4 si los códecs caben, si no MKV. |
| **Vídeo compatible (MP4)** | H.264 + AAC hasta 1080p. Se reproduce en cualquier tele, móvil o editor. |
| **Audio original** | El mejor audio tal como se publicó (normalmente Opus ~160 kbps o AAC), sin recodificar. |
| **MP3 320** | Recodificado a MP3 320 kbps para reproductores antiguos y coches. |

### Spotify, Deezer y Apple Music: cómo funciona de verdad

Estos servicios protegen su audio con DRM, y **Downloady nunca se salta el DRM**. En su lugar, lee la
información pública de la canción (título, artistas, álbum, número de pista, fecha y carátula) y busca esa
misma canción en **YouTube Music**, comprobando artista, título y duración. Después descarga ese audio y lo
etiqueta con los datos y la carátula del servicio. El enlace de YouTube Music que ha usado se guarda y aparece
junto a cada canción, así que siempre puedes revisar la coincidencia.

Por tanto, la calidad es la de YouTube Music, no la de Spotify: normalmente Opus ~160 kbps, o AAC 256 kbps si
activas las cookies del navegador con una cuenta de YouTube Premium. No hacen falta claves de API ni cuenta de
Spotify. Sin iniciar sesión, Spotify solo publica las primeras **100 canciones** de una lista. Si una lista es
más larga, Downloady la marca como **incompleta** y te avisa.

## Ajustes útiles

- **Cookies del navegador.** Si YouTube dice *"Confirma que no eres un bot"* (habitual con VPN), o un vídeo
  tiene restricción de edad o es solo para miembros, elige tu navegador en **Ajustes → Cookies del navegador**.
  yt-dlp lee las cookies en tu equipo y nunca salen de él.
- **Organización de carpetas.** Puedes editar las plantillas (`{artist}`, `{album}`, `{title}`, `{uploader}`,
  `{platform}`...) y ver un ejemplo en vivo.
- **Subtítulos, SponsorBlock, resolución máxima y descargas en paralelo** están en Ajustes.

## Preguntas frecuentes

**¿Es legal?** Downloady es una herramienta, como un navegador o yt-dlp. Úsalo con contenido tuyo, con licencia
libre o que puedas descargar para uso personal, y respeta las condiciones de cada plataforma y la ley de
propiedad intelectual de tu país. Downloady no rompe el DRM.

**¿Por qué falla una descarga?** Abre **Cola**: cada error tiene una explicación en lenguaje claro. La mayoría
de los fallos vienen de cambios internos en la web. Actualiza el motor con `uv tool upgrade downloady`.

**¿Envía mis datos a algún sitio?** No. Solo se conecta a las webs de las que descargas (y a PyPI, para
comprobar si hay un yt-dlp nuevo).

## Licencia

[MIT](LICENSE). Las dependencias mantienen sus propias licencias.
