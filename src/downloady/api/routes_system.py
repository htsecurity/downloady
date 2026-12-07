"""``/api/health`` and ``/api/system``."""

from __future__ import annotations

import asyncio
import logging

from fastapi import APIRouter

from downloady import __version__
from downloady.api.deps import State, TokenRequired
from downloady.models import SystemInfo
from downloady.system import PYPI_TIMEOUT, get_system_info, latest_yt_dlp

log = logging.getLogger(__name__)

router = APIRouter(prefix="/api")


@router.get("/health")
async def health() -> dict[str, str]:
    return {"app": "downloady", "version": __version__}


async def _latest_within_timeout() -> str | None:
    """httpx timeouts are per phase; this caps the whole PyPI lookup."""
    try:
        return await asyncio.wait_for(asyncio.to_thread(latest_yt_dlp), timeout=PYPI_TIMEOUT)
    except TimeoutError:
        log.info("PyPI version check took longer than %.0f s; skipped", PYPI_TIMEOUT)
        return None


@router.get("/system", dependencies=TokenRequired)
async def system(state: State) -> SystemInfo:
    settings = state.settings.get()
    info, latest = await asyncio.gather(
        asyncio.to_thread(get_system_info, settings, check_latest=False),
        _latest_within_timeout(),
    )
    return info.model_copy(update={"latest_yt_dlp": latest})
