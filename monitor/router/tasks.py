"""GET /api/tasks endpoints."""

from __future__ import annotations
from typing import Optional
from fastapi import APIRouter, HTTPException, Query
from monitor import db
from monitor.router.ws import _task_to_response
from monitor.models import EventRecord

router = APIRouter()


@router.get("/api/tasks")
async def list_tasks(
    run_id: Optional[str] = Query(default=None),
    status: Optional[str] = Query(default=None),
) -> dict:
    tasks_raw = await db.get_all_tasks(run_id=run_id, status=status)
    return {"tasks": [_task_to_response(t).model_dump() for t in tasks_raw]}


@router.get("/api/tasks/{task_id}/events")
async def get_task_events(
    task_id: str,
    limit:      int = Query(default=100, ge=1, le=1000),
    offset:     int = Query(default=0, ge=0),
    event_type: Optional[str] = Query(default=None),
) -> dict:
    task = await db.get_task(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="Task not found")
    total  = await db.count_task_events(task_id, event_type=event_type)
    events = await db.get_task_events(task_id, limit=limit, offset=offset,
                                      event_type=event_type)
    records = [
        EventRecord(
            id=e["id"],
            event_type=e["event_type"],
            received_at=e["received_at"],
            strategy_time=e.get("strategy_time"),
            payload=e["payload"],
        ).model_dump()
        for e in events
    ]
    return {"task_id": task_id, "total": total, "events": records}


@router.get("/api/tasks/{task_id}")
async def get_task(task_id: str) -> dict:
    task_row = await db.get_task(task_id)
    if task_row is None:
        raise HTTPException(status_code=404, detail="Task not found")
    recent_raw = await db.get_task_events(task_id, limit=50, offset=0)
    task = _task_to_response(task_row)
    data = task.model_dump()
    data["recent_events"] = [
        EventRecord(
            id=e["id"],
            event_type=e["event_type"],
            received_at=e["received_at"],
            strategy_time=e.get("strategy_time"),
            payload=e["payload"],
        ).model_dump()
        for e in recent_raw
    ]
    return data
