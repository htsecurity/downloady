"""FastAPI application factory."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Iterable
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.middleware.cors import CORSMiddleware

from downloady import __version__
from downloady.api import (
    routes_events,
    routes_jobs,
    routes_library,
    routes_settings,
    routes_static,
    routes_system,
)
from downloady.api.deps import AppState
from downloady.db import Database
from downloady.events import EventBus
from downloady.jobs import JobConflictError, JobManager, JobNotFoundError, Router
from downloady.paths import AppPaths, default_download_dir
from downloady.security import (
    EXTENSION_ORIGIN_REGEX,
    TOKEN_HEADER,
    SecurityMiddleware,
    load_or_create_token,
)
from downloady.settings_store import SettingsStore

log = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
SSE_PING_INTERVAL = 15.0


def default_router() -> Router:
    """The real engines (imported lazily: heavy, and optional in tests)."""
    from downloady.engines.router import EngineRouter

    router: Router = EngineRouter()
    return router


def _build_state(
    router: Router | None,
    paths: AppPaths,
    static_dir: Path,
    sse_ping_interval: float,
) -> AppState:
    paths.ensure()
    db = Database(paths.db_file)
    settings = SettingsStore(paths.settings_file, default_download_dir())
    events = EventBus()
    active_router = router if router is not None else default_router()
    manager = JobManager(db, settings, active_router, events, paths.thumbs_dir)
    return AppState(
        paths=paths,
        db=db,
        settings=settings,
        events=events,
        manager=manager,
        router=active_router,
        token=load_or_create_token(paths.token_file),
        static_dir=static_dir,
        sse_ping_interval=sse_ping_interval,
    )


def create_app(
    *,
    router: Router | None = None,
    config_dir: Path | None = None,
    data_dir: Path | None = None,
    static_dir: Path | None = None,
    extra_hosts: Iterable[str] | None = None,
    sse_ping_interval: float = SSE_PING_INTERVAL,
) -> FastAPI:
    """Build the app. Paths default to ``downloady.paths`` (env overrides apply)."""
    paths = AppPaths.from_env(config=config_dir, data=data_dir)
    state = _build_state(router, paths, static_dir or STATIC_DIR, sse_ping_interval)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        await state.manager.start()
        try:
            yield
        finally:
            state.events.close()
            await state.manager.stop()
            state.db.close()

    app = FastAPI(
        title="Downloady",
        version=__version__,
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.downloady = state
    _install_middleware(app, extra_hosts)
    _install_error_handlers(app)
    for module in (routes_system, routes_jobs, routes_events, routes_library, routes_settings):
        app.include_router(module.router)
    app.include_router(routes_static.router)  # catch-all: must be last
    return app


def _install_middleware(app: FastAPI, extra_hosts: Iterable[str] | None) -> None:
    # Starlette runs the LAST added middleware first: security checks wrap CORS.
    app.add_middleware(
        CORSMiddleware,
        allow_origin_regex=EXTENSION_ORIGIN_REGEX,
        allow_methods=["GET", "POST", "PUT", "DELETE"],
        allow_headers=[TOKEN_HEADER, "Content-Type"],
        allow_credentials=False,
        max_age=600,
    )
    app.add_middleware(SecurityMiddleware, extra_hosts=extra_hosts)


def _install_error_handlers(app: FastAPI) -> None:
    async def not_found(_request: Request, _exc: Exception) -> JSONResponse:
        return JSONResponse({"detail": "job_not_found"}, status_code=404)

    async def conflict(_request: Request, exc: Exception) -> JSONResponse:
        return JSONResponse({"detail": str(exc) or "conflict"}, status_code=409)

    app.add_exception_handler(JobNotFoundError, not_found)
    app.add_exception_handler(JobConflictError, conflict)
