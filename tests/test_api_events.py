from __future__ import annotations

import json
from collections.abc import Iterator

from tests.conftest import Api


def frames(lines: Iterator[str]) -> Iterator[tuple[str, str]]:
    """Group SSE lines into (event, data) pairs; comments are yielded as ("comment", text)."""
    event, data = "message", ""
    for line in lines:
        if line.startswith(":"):
            yield "comment", line[1:].strip()
        elif line.startswith("event:"):
            event = line.split(":", 1)[1].strip()
        elif line.startswith("data:"):
            data += line.split(":", 1)[1].strip()
        elif line == "" and data:
            yield event, data
            event, data = "message", ""


def test_events_stream_sends_connected_job_events_and_pings(api: Api) -> None:
    with api.client.stream("GET", f"/api/events?token={api.token}") as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        stream = frames(response.iter_lines())
        assert next(stream) == ("comment", "connected")

        created = api.client.post(
            "/api/jobs", json={"urls": ["https://example.com/ok/1"]}, headers=api.auth
        ).json()["items"][0]

        seen: list[tuple[str, str]] = []
        for name, data in stream:
            seen.append((name, data))
            if name == "job" and json.loads(data)["status"] == "completed":
                break
        names = [n for n, _ in seen]
        assert names[0] == "job" and json.loads(seen[0][1])["id"] == created["id"]
        assert "library" in names
        library = json.loads(next(d for n, d in seen if n == "library"))
        assert library["action"] == "added"

        name, text = next(stream)  # nothing else happens: the 0.2 s ping arrives
        assert (name, text) == ("comment", "ping")


def test_settings_change_is_broadcast(api: Api) -> None:
    current = api.client.get("/api/settings", headers=api.auth).json()
    with api.client.stream("GET", "/api/events", headers=api.auth) as response:
        stream = frames(response.iter_lines())
        assert next(stream) == ("comment", "connected")

        api.client.put("/api/settings", json={**current, "lyrics": False}, headers=api.auth)

        name, data = next(f for f in stream if f[0] != "comment")
        assert name == "settings"
        assert json.loads(data)["lyrics"] is False


def test_events_require_token(api: Api) -> None:
    assert api.client.get("/api/events").status_code == 401
