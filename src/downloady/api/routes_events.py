"""``GET /api/events``: Server-Sent Events."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

from downloady.api.deps import State, TokenRequired
from downloady.events import Subscription

router = APIRouter(prefix="/api", dependencies=TokenRequired)


async def event_stream(
    request: Request, sub: Subscription, ping_interval: float
) -> AsyncIterator[str]:
    """Yield SSE frames until the client disconnects or the subscription ends."""
    try:
        yield ": connected\n\n"
        while True:
            try:
                event = await asyncio.wait_for(sub.get(), timeout=ping_interval)
            except TimeoutError:
                if await request.is_disconnected():
                    return
                yield ": ping\n\n"
                continue
            if event is None:
                return
            yield event.encode()
    finally:
        sub.close()


@router.get("/events")
async def events(request: Request, state: State) -> StreamingResponse:
    sub = state.events.subscribe()  # subscribe now so nothing published after 200 is lost
    return StreamingResponse(
        event_stream(request, sub, state.sse_ping_interval),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
