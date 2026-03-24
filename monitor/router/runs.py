"""GET /api/runs endpoints."""

from __future__ import annotations
from typing import List, Optional
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel
from monitor import db
from monitor.router.ws import _run_to_response, _task_to_response, manager
from monitor.models import RunResponse, TaskResponse

router = APIRouter()


class DeleteRunsRequest(BaseModel):
    run_ids: List[str]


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


@router.delete("/api/runs")
async def delete_runs(run_ids: Optional[str] = Query(default=None)) -> dict:
    """Delete one or more runs. Accepts either:
    - Query param: ?run_ids=run1,run2,run3
    - JSON body: {"run_ids": ["run1", "run2"]} (handled by separate endpoint below)
    """
    if not run_ids:
        return {"deleted": 0, "tasks_deleted": 0}
    ids = [r.strip() for r in run_ids.split(",") if r.strip()]
    tasks_deleted = await db.delete_runs(ids)
    # Broadcast deletion to connected clients
    for run_id in ids:
        await manager.broadcast({"type": "run_deleted", "data": {"run_id": run_id}})
    return {"deleted": len(ids), "tasks_deleted": tasks_deleted}


@router.post("/api/runs/delete")
async def delete_runs_batch(req: DeleteRunsRequest) -> dict:
    """Delete multiple runs by JSON body (for batch operations)."""
    if not req.run_ids:
        return {"deleted": 0, "tasks_deleted": 0}
    tasks_deleted = await db.delete_runs(req.run_ids)
    for run_id in req.run_ids:
        await manager.broadcast({"type": "run_deleted", "data": {"run_id": run_id}})
    return {"deleted": len(req.run_ids), "tasks_deleted": tasks_deleted}
