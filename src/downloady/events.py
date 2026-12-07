"""In-process pub/sub for Server-Sent Events.

``publish`` may be called from any thread (engine workers report progress from threads);
delivery always happens on the event loop. Each subscriber has a bounded queue; a
subscriber that falls behind is dropped (its stream ends and the browser reconnects and
reloads the state with ``GET /api/jobs``).
"""

from __future__ import annotations

import asyncio
import json
import logging
import threading
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass

from pydantic import BaseModel

log = logging.getLogger(__name__)

DEFAULT_QUEUE_SIZE = 512


@dataclass(frozen=True)
class Event:
    name: str
    data: str  # JSON text

    def encode(self) -> str:
        """SSE wire format."""
        lines = "".join(f"data: {line}\n" for line in self.data.splitlines() or [""])
        return f"event: {self.name}\n{lines}\n"


def _to_json(payload: BaseModel | Mapping[str, object]) -> str:
    if isinstance(payload, BaseModel):
        return payload.model_dump_json()
    return json.dumps(
        {
            key: value.model_dump(mode="json") if isinstance(value, BaseModel) else value
            for key, value in payload.items()
        }
    )


class Subscription:
    """An async iterator of events. Ends when dropped or when the bus closes."""

    def __init__(self, bus: EventBus, maxsize: int) -> None:
        self._bus = bus
        self.queue: asyncio.Queue[Event | None] = asyncio.Queue(maxsize=maxsize)
        self.closed = False

    def close(self) -> None:
        self._bus.unsubscribe(self)

    async def get(self) -> Event | None:
        """Next event, or ``None`` when the subscription has ended."""
        if self.closed and self.queue.empty():
            return None
        return await self.queue.get()

    def __aiter__(self) -> AsyncIterator[Event]:
        return self._iterate()

    async def _iterate(self) -> AsyncIterator[Event]:
        while True:
            event = await self.get()
            if event is None:
                return
            yield event


class EventBus:
    def __init__(self, *, queue_size: int = DEFAULT_QUEUE_SIZE) -> None:
        self._queue_size = queue_size
        self._subscribers: set[Subscription] = set()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._lock = threading.Lock()

    def bind(self, loop: asyncio.AbstractEventLoop) -> None:
        """Remember the loop that owns the subscribers (call from that loop)."""
        self._loop = loop

    @property
    def subscriber_count(self) -> int:
        return len(self._subscribers)

    def subscribe(self) -> Subscription:
        """Must be called on the event loop."""
        if self._loop is None:
            self._loop = asyncio.get_running_loop()
        sub = Subscription(self, self._queue_size)
        with self._lock:
            self._subscribers.add(sub)
        return sub

    def unsubscribe(self, sub: Subscription) -> None:
        with self._lock:
            self._subscribers.discard(sub)
        sub.closed = True

    def publish(self, name: str, payload: BaseModel | Mapping[str, object]) -> None:
        """Thread-safe. Serialises now (so later changes to ``payload`` do not leak)."""
        event = Event(name, _to_json(payload))
        loop = self._loop
        if loop is None or loop.is_closed():
            return
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is loop:
            self._deliver(event)
            return
        try:
            loop.call_soon_threadsafe(self._deliver, event)
        except RuntimeError:  # loop closed between the check and the call
            log.debug("Event %s dropped: loop closed", name)

    def _deliver(self, event: Event) -> None:
        with self._lock:
            subscribers = list(self._subscribers)
        for sub in subscribers:
            try:
                sub.queue.put_nowait(event)
            except asyncio.QueueFull:
                log.warning("Dropping a slow event subscriber")
                self._drop(sub)

    def _drop(self, sub: Subscription) -> None:
        self.unsubscribe(sub)
        while not sub.queue.empty():
            sub.queue.get_nowait()
        sub.queue.put_nowait(None)

    def close(self) -> None:
        """End every subscription (server shutdown). Must be called on the loop."""
        with self._lock:
            subscribers = list(self._subscribers)
        for sub in subscribers:
            self._drop(sub)
