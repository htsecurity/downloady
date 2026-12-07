from __future__ import annotations

from typing import Any

from downloady.models import ErrorCode, JobStatus
from tests.conftest import Api, wait_until

OK = "https://example.com/ok/1"
BLOCK = "https://example.com/block/1"
PLAYLIST = "https://example.com/playlist/1"


def create(api: Api, *urls: str, **extra: Any) -> list[dict[str, Any]]:
    response = api.client.post("/api/jobs", json={"urls": list(urls), **extra}, headers=api.auth)
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["total"] == len(urls)
    items: list[dict[str, Any]] = body["items"]
    return items


def job(api: Api, job_id: str) -> dict[str, Any]:
    response = api.client.get(f"/api/jobs/{job_id}", headers=api.auth)
    assert response.status_code == 200
    data: dict[str, Any] = response.json()
    return data


def wait_status(api: Api, job_id: str, *statuses: str) -> dict[str, Any]:
    wait_until(lambda: job(api, job_id)["status"] in statuses)
    return job(api, job_id)


def test_inspect_returns_result(api: Api) -> None:
    response = api.client.post("/api/inspect", json={"url": OK}, headers=api.auth)

    assert response.status_code == 200
    assert response.json()["engine"] == "fake"


def test_inspect_engine_error_is_422_with_code(api: Api) -> None:
    api.router.inspect_error[OK] = ErrorCode.UNSUPPORTED_URL

    response = api.client.post("/api/inspect", json={"url": OK}, headers=api.auth)

    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "unsupported_url"


def test_inspect_unexpected_error_is_422_unknown(api: Api) -> None:
    def broken(_url: str, _settings: object) -> None:
        raise RuntimeError("bug")

    api.router.inspect = broken  # type: ignore[method-assign,assignment]

    response = api.client.post("/api/inspect", json={"url": OK}, headers=api.auth)

    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "unknown"


def test_invalid_url_is_rejected_by_validation(api: Api) -> None:
    response = api.client.post("/api/jobs", json={"urls": ["file:///etc/passwd"]}, headers=api.auth)

    assert response.status_code == 422


def test_raw_ytdlp_options_are_rejected(api: Api) -> None:
    response = api.client.post(
        "/api/jobs",
        json={"urls": [OK], "options": {"exec": "rm -rf ~"}},
        headers=api.auth,
    )

    assert response.status_code == 422


def test_create_job_runs_to_completion(api: Api) -> None:
    [created] = create(api, OK, preset="video_best", options={"max_height": 1080})

    assert created["status"] == "queued" and created["phase"] == "resolving"
    done = wait_status(api, created["id"], "completed")
    assert done["preset"] == "video_best"
    assert len(done["library_item_ids"]) == 1


def test_list_jobs_filters_and_children(api: Api) -> None:
    api.router.collections[PLAYLIST] = [OK, "https://example.com/ok/2"]
    [parent] = create(api, PLAYLIST)
    wait_status(api, parent["id"], "completed")
    [blocked] = create(api, BLOCK)
    wait_until(lambda: api.router.engine.active == 1)

    all_jobs = api.client.get("/api/jobs", headers=api.auth).json()
    active = api.client.get("/api/jobs?status=active", headers=api.auth).json()
    finished = api.client.get("/api/jobs?status=finished&limit=1", headers=api.auth).json()
    children = api.client.get(f"/api/jobs?parent_id={parent['id']}", headers=api.auth).json()

    assert [j["id"] for j in all_jobs["items"]] == [blocked["id"], parent["id"]]
    assert [j["id"] for j in active["items"]] == [blocked["id"]]
    assert finished["total"] == 1
    assert [j["url"] for j in children["items"]] == [OK, "https://example.com/ok/2"]
    assert all(c["parent_id"] == parent["id"] for c in children["items"])
    api.client.post(f"/api/jobs/{blocked['id']}/cancel", headers=api.auth)


def test_list_jobs_rejects_bad_query(api: Api) -> None:
    assert api.client.get("/api/jobs?limit=0", headers=api.auth).status_code == 422
    assert api.client.get("/api/jobs?status=weird", headers=api.auth).status_code == 422


def test_cancel_retry_delete_flow(api: Api) -> None:
    [created] = create(api, BLOCK)
    wait_until(lambda: api.router.engine.active == 1)

    canceled = api.client.post(f"/api/jobs/{created['id']}/cancel", headers=api.auth)
    again = api.client.post(f"/api/jobs/{created['id']}/cancel", headers=api.auth)
    wait_until(lambda: api.router.engine.active == 0)
    retried = api.client.post(f"/api/jobs/{created['id']}/retry", headers=api.auth)
    wait_until(lambda: api.router.engine.active == 1)
    deleted = api.client.delete(f"/api/jobs/{created['id']}", headers=api.auth)

    assert canceled.status_code == 200 and canceled.json()["status"] == "canceled"
    assert again.status_code == 409
    assert retried.status_code == 200 and retried.json()["status"] == "queued"
    assert deleted.status_code == 204
    assert api.client.get(f"/api/jobs/{created['id']}", headers=api.auth).status_code == 404
    wait_until(lambda: api.router.engine.active == 0)


def test_retry_completed_job_is_409(api: Api) -> None:
    [created] = create(api, OK)
    wait_status(api, created["id"], "completed")

    response = api.client.post(f"/api/jobs/{created['id']}/retry", headers=api.auth)

    assert response.status_code == 409


def test_unknown_job_is_404(api: Api) -> None:
    for method, path in [
        ("GET", "/api/jobs/nope"),
        ("POST", "/api/jobs/nope/cancel"),
        ("POST", "/api/jobs/nope/retry"),
        ("DELETE", "/api/jobs/nope"),
    ]:
        response = api.client.request(method, path, headers=api.auth)
        assert response.status_code == 404, path


def test_clear_finished(api: Api) -> None:
    [created] = create(api, OK)
    wait_status(api, created["id"], "completed")

    response = api.client.post("/api/jobs/clear", headers=api.auth)

    assert response.json() == {"removed": 1}
    assert api.client.get("/api/jobs", headers=api.auth).json()["total"] == 0


def test_failed_job_exposes_error_code(api: Api) -> None:
    [created] = create(api, "https://example.com/fail/login_required/1")

    done = wait_status(api, created["id"], JobStatus.FAILED.value)

    assert done["error_code"] == "login_required"
