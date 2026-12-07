"""``/api/settings``."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, HTTPException, status

from downloady.api.deps import State, TokenRequired
from downloady.models import Settings
from downloady.settings_store import SettingsError

router = APIRouter(prefix="/api", dependencies=TokenRequired)


@router.get("/settings")
async def get_settings(state: State) -> Settings:
    return state.settings.get()


@router.put("/settings")
async def put_settings(body: Settings, state: State) -> Settings:
    try:
        saved = await asyncio.to_thread(state.settings.save, body)
    except SettingsError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    state.events.publish("settings", saved)
    state.manager.notify_settings_changed()
    return saved
