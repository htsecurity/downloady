# Downloady server image. Build from the repo root:
#   docker build -f docker/Dockerfile -t downloady .
# or simply: docker compose up -d --build

ARG PYTHON_IMAGE=python:3.13-slim

# ---------------------------------------------------------------- build: venv with uv
FROM ${PYTHON_IMAGE} AS build
COPY --from=ghcr.io/astral-sh/uv:0.13.13 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PYTHON=/usr/local/bin/python3 \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_NO_CACHE=1
WORKDIR /src
# Dependencies first (cached until pyproject.toml / uv.lock change).
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project
# Then the project itself (non-editable, so /src is not needed at runtime).
COPY README.md LICENSE ./
COPY src ./src
RUN uv sync --locked --no-dev --no-editable

# ---------------------------------------------------------------- runtime
FROM ${PYTHON_IMAGE}
LABEL org.opencontainers.image.title="Downloady" \
      org.opencontainers.image.description="Free, local downloader for YouTube, Spotify and 1800+ sites" \
      org.opencontainers.image.source="https://github.com/htsecurity/downloady" \
      org.opencontainers.image.licenses="MIT"

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

ARG UID=1000
ARG GID=1000
RUN groupadd --gid "${GID}" downloady \
    && useradd --uid "${UID}" --gid "${GID}" --create-home --shell /usr/sbin/nologin downloady \
    && mkdir -p /downloads /data/config \
    && chown -R downloady:downloady /downloads /data

# Owned by root: the app user can run the venv but not change it (no .pth/.py planting).
COPY --from=build /opt/venv /opt/venv

ENV PATH="/opt/venv/bin:${PATH}" \
    PYTHONUNBUFFERED=1 \
    DOWNLOADY_HOST=0.0.0.0 \
    DOWNLOADY_PORT=9797 \
    DOWNLOADY_DOWNLOAD_DIR=/downloads \
    DOWNLOADY_DATA_DIR=/data \
    DOWNLOADY_CONFIG_DIR=/data/config \
    DOWNLOADY_NO_REVEAL=1 \
    DOWNLOADY_IN_CONTAINER=1

USER downloady
WORKDIR /home/downloady
EXPOSE 9797

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import os, sys, urllib.request; port = os.environ.get('DOWNLOADY_PORT', '9797'); r = urllib.request.urlopen(f'http://127.0.0.1:{port}/api/health', timeout=4); sys.exit(0 if r.status == 200 else 1)"]

# 0.0.0.0 is the container's own interface; compose publishes it on 127.0.0.1 only.
# DOWNLOADY_IN_CONTAINER=1 makes the CLI log a neutral note about this bind instead of
# the LAN-exposure warning (the port is reachable only where Docker publishes it).
# The Host allowlist still applies and no page ever contains the token: it is printed
# in the logs (docker compose logs downloady) and by `downloady token`.
CMD ["downloady", "serve", "--no-open", "--i-know-what-im-doing"]
