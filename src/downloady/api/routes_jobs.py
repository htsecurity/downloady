"""``/api/inspect`` and ``/api/jobs``."""

from __future__ import annotations

import asyncio
import logging
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, Response, status

from downloady.api.deps import State, TokenRequired
from downloady.engines.base import EngineError
from downloady.models import (
    CreateJobsRequest,
    ErrorCode,
    InspectRequest,
    InspectResult,
    Job,
    JobList,
)

log = logging.getLogger(__name__)

router = APIRouter(prefix="/api", dependencies=TokenRequired)


def _engine_error(code: ErrorCode, message: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        detail={"code": code.value, "message": message},
    )


@router.post("/inspect")
async def inspect(body: InspectRequest, state: State) -> InspectResult:
    settings = state.settings.get()
    try:
        return await asyncio.to_thread(state.router.inspect, body.url, settings)
    except EngineError as exc:
        raise _engine_error(exc.code, exc.message) from exc
    except Exception as exc:
        log.exception("Inspect failed for %s", body.url)
        raise _engine_error(ErrorCode.UNKNOWN, f"{type(exc).__name__}: {exc}") from exc


@router.post("/jobs", status_code=status.HTTP_201_CREATED)
async def create_jobs(body: CreateJobsRequest, state: State) -> JobList:
    jobs = await state.manager.create_jobs(body)
    return JobList(items=jobs, total=len(jobs))


@router.get("/jobs")
async def list_jobs(
    state: State,
    status_filter: Annotated[Literal["active", "finished", "all"], Query(alias="status")] = "all",
    parent_id: str | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> JobList:
    items, total = state.db.list_jobs(
        status=status_filter, parent_id=parent_id, limit=limit, offset=offset
    )
    return JobList(items=state.manager.fresh(items), total=total)


@router.post("/jobs/clear")
async def clear_jobs(state: State) -> dict[str, int]:
    return {"removed": await state.manager.clear_finished()}


@router.get("/jobs/{job_id}")
async def get_job(job_id: str, state: State) -> Job:
    return state.manager.get(job_id)


@router.post("/jobs/{job_id}/cancel")
async def cancel_job(job_id: str, state: State) -> Job:
    return await state.manager.cancel(job_id)


@router.post("/jobs/{job_id}/retry")
async def retry_job(job_id: str, state: State) -> Job:
    return await state.manager.retry(job_id)


@router.delete("/jobs/{job_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_job(job_id: str, state: State) -> Response:
    await state.manager.remove(job_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
