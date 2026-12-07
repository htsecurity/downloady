"""Shared state and FastAPI dependencies."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status

from downloady.db import Database
from downloady.events import EventBus
from downloady.jobs import JobManager, Router
from downloady.paths import AppPaths
from downloady.security import extract_token, tokens_equal
from downloady.settings_store import SettingsStore


@dataclass(frozen=True)
class AppState:
    paths: AppPaths
    db: Database
    settings: SettingsStore
    events: EventBus
    manager: JobManager
    router: Router
    token: str
    static_dir: Path
    sse_ping_interval: float


def get_state(request: Request) -> AppState:
    state: AppState = request.app.state.downloady
    return state


State = Annotated[AppState, Depends(get_state)]


def require_token(request: Request, state: State) -> None:
    """Header ``X-Downloady-Token``, or ``?token=`` for GET on media and SSE routes."""
    given = extract_token(request.method, request.url.path, request.headers, request.query_params)
    if not tokens_equal(given, state.token):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid_token")


TokenRequired = [Depends(require_token)]
