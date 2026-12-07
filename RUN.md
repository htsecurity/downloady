# Run

## First time

You need [uv](https://docs.astral.sh/uv/), ffmpeg, and for UI/extension work Node 22+ with pnpm 10.

```bash
uv sync          # Python package + dev tools (ruff, mypy, pytest)
pnpm install     # web UI + extension tooling (only needed to change the UI or the extension)
```

## Start

| What | Command | URL |
|---|---|---|
| App (server + built UI) | `uv run downloady` | opens `http://127.0.0.1:9797/#token=…` |
| Server only | `uv run downloady serve --no-open` | prints the same `#token=` link |
| UI with hot reload | `pnpm --filter downloady-web dev` (server must be running) | `http://localhost:5173/#token=…` |
| Docker | `mkdir -p downloads data && docker compose up -d --build` | link in `docker compose logs downloady` |
| Extension | `chrome://extensions` → Developer mode → Load unpacked → `extension/` | pairs when you open the app in that browser |

The built UI lives in `src/downloady/static/` and is committed. After changing `web/`, rebuild it with
`pnpm build:web` (CI fails if the committed build differs).

### A throwaway instance that does not touch your real library

```bash
export DOWNLOADY_CONFIG_DIR=/tmp/dl-dev/config DOWNLOADY_DATA_DIR=/tmp/dl-dev/data DOWNLOADY_DOWNLOAD_DIR=/tmp/dl-dev/downloads
uv run downloady serve --no-open --port 9798
```

## Test logins (dev only)

There are no accounts. The API is protected by a random pairing token created on first start:

```bash
uv run downloady token     # prints it; paste it on the connect screen or in the extension options
```

The `#token=` link signs the browser in and is then removed from the address bar. Set `DOWNLOADY_TOKEN` to
pin a token for a dev or Docker instance (16–512 printable ASCII characters, no spaces, or the server refuses
to start). Binding anything other than loopback needs `DOWNLOADY_ALLOWED_HOSTS` or `--i-know-what-im-doing`.

## Checks

```bash
uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pytest
pnpm check                 # web UI and extension: typecheck, eslint, tests
uv run pytest -m network   # optional: real downloads of freely licensed media (slow, needs internet)
```

## Stop

`Ctrl+C` in the terminal running Downloady, or `docker compose down`.
