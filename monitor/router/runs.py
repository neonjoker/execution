"""GET /api/runs endpoints."""

from __future__ import annotations
from fastapi import APIRouter, HTTPException
from monitor import db
from monitor.router.ws import _run_to_response, _task_to_response
from monitor.models import RunResponse, TaskResponse

router = APIRouter()


@router.get("/api/runs")
async def list_runs() -> dict:
    runs_raw  = await db.get_all_runs()
    tasks_raw = await db.get_all_tasks()
    runs = [_run_to_response(r, tasks_raw) for r in runs_raw]
    return {"runs": [r.model_dump() for r in runs]}


@router.get("/api/runs/{run_id}")
async def get_run(run_id: str) -> dict:
    run_row = await db.get_run(run_id)
    if run_row is None:
        raise HTTPException(status_code=404, detail="Run not found")
    tasks_raw = await db.get_all_tasks(run_id=run_id)
    run = _run_to_response(run_row, tasks_raw)
    data = run.model_dump()
    data["tasks"] = [_task_to_response(t).model_dump() for t in tasks_raw]
    return data
