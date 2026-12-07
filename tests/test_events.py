from __future__ import annotations

import asyncio
import json
import threading

from downloady.events import Event, EventBus
from downloady.models import Job


def test_event_encoding_is_sse_frame() -> None:
    assert Event("job", '{"a": 1}').encode() == 'event: job\ndata: {"a": 1}\n\n'
    assert Event("x", "l1\nl2").encode() == "event: x\ndata: l1\ndata: l2\n\n"


def test_publish_on_loop_reaches_every_subscriber() -> None:
    async def scenario() -> None:
        bus = EventBus()
        first, second = bus.subscribe(), bus.subscribe()

        bus.publish("job", Job(id="j", url="https://e.com/x"))

        for sub in (first, second):
            event = await asyncio.wait_for(sub.get(), 1)
            assert event is not None and event.name == "job"
            assert json.loads(event.data)["id"] == "j"

    asyncio.run(scenario())


def test_publish_from_thread_and_mapping_payload() -> None:
    async def scenario() -> None:
        bus = EventBus()
        bus.bind(asyncio.get_running_loop())
        sub = bus.subscribe()
        job = Job(id="j", url="https://e.com/x")

        thread = threading.Thread(
            target=bus.publish, args=("library", {"action": "added", "item": job})
        )
        thread.start()
        thread.join()

        event = await asyncio.wait_for(sub.get(), 1)
        assert event is not None
        assert json.loads(event.data) == {"action": "added", "item": job.model_dump(mode="json")}

    asyncio.run(scenario())


def test_slow_subscriber_is_dropped_and_others_keep_receiving() -> None:
    async def scenario() -> None:
        bus = EventBus(queue_size=2)
        slow = bus.subscribe()
        fast = bus.subscribe()

        for i in range(3):
            bus.publish("n", {"i": i})
            await asyncio.wait_for(fast.get(), 1)

        assert bus.subscriber_count == 1
        assert await slow.get() is None
        assert [e async for e in slow] == []

    asyncio.run(scenario())


def test_close_ends_iteration_and_unsubscribe() -> None:
    async def scenario() -> None:
        bus = EventBus()
        sub = bus.subscribe()
        bus.publish("a", {"x": 1})

        bus.close()

        assert [e.name async for e in sub] == []  # pending events are discarded on close
        assert bus.subscriber_count == 0

    asyncio.run(scenario())


def test_publish_without_loop_or_after_close_is_a_no_op() -> None:
    bus = EventBus()
    bus.publish("a", {"x": 1})  # no loop bound yet

    loop = asyncio.new_event_loop()
    bus.bind(loop)
    loop.close()
    bus.publish("a", {"x": 1})  # closed loop
