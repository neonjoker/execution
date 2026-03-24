"""POST /api/events — event ingestion endpoint."""

from __future__ import annotations
import logging
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Response
from pydantic import ValidationError

from monitor import db
from monitor.events import parse_event, EventType
from monitor.progress import calc_progress_pct

logger = logging.getLogger(__name__)

router = APIRouter()


@router.post("/api/events", status_code=202)
async def ingest_event(payload: dict) -> Response:
    """Accept a structured event, persist it, and push WebSocket updates."""
    try:
        event = parse_event(payload)
    except (ValidationError, ValueError, KeyError) as exc:
        logger.warning("Event schema validation failed: %s | payload=%s", exc, payload)
        return Response(status_code=202)  # swallow — don't 5xx

    try:
        await _process_event(event, payload)
    except Exception as exc:
        logger.exception("Error processing event: %s", exc)
        # Still return 202 — client should not retry on server errors
    return Response(status_code=202)


async def _process_event(event: Any, raw: dict) -> None:
    from monitor.router.ws import manager, _task_to_response, _run_to_response

    et = event.event_type
    task_id = event.task_id
    run_id  = event.run_id
    timestamp = getattr(event, "timestamp", None)

    # Persist raw event
    await db.insert_event(task_id, run_id, et.value, timestamp, raw)

    if et == EventType.task_started:
        # Auto-create run (idempotent) then task
        await db.upsert_run(
            run_id,
            event.template_name,
            event.version,
            event.codename,
            event.orders_tag,
        )
        await db.upsert_task(
            task_id, run_id, event.pid, event.trade_date,
            event.worker_index, event.total_orders,
        )
        # Broadcast new run + task
        runs_raw  = await db.get_all_runs()
        tasks_raw = await db.get_all_tasks()
        run_row   = next((r for r in runs_raw if r["run_id"] == run_id), None)
        task_row  = next((t for t in tasks_raw if t["task_id"] == task_id), None)
        if run_row:
            await manager.broadcast({
                "type": "run_added",
                "data": _run_to_response(run_row, tasks_raw).model_dump(),
            })
        if task_row:
            await manager.broadcast({
                "type": "task_added",
                "data": _task_to_response(task_row).model_dump(),
            })

    elif et in (EventType.heartbeat, EventType.progress):
        # Compute progress
        strategy_time: datetime | None = None
        try:
            strategy_time = datetime.fromisoformat(timestamp) if timestamp else None
        except ValueError:
            pass
        explicit_pct = getattr(event, "progress_pct", None)
        pct = calc_progress_pct(strategy_time, explicit_pct)

        # Build stats snapshot from heartbeat fields
        stats = None
        if et == EventType.heartbeat:
            stats = {
                k: getattr(event, k)
                for k in ("pending_child_orders", "total_filled_volume",
                           "total_volume", "trade_count")
                if getattr(event, k, None) is not None
            }

        await db.update_task_heartbeat(
            task_id,
            event.completed_orders,
            event.total_orders,
            pct,
            stats or None,
        )
        task_row = await db.get_task(task_id)
        if task_row:
            await manager.broadcast({
                "type": "task_update",
                "data": _task_to_response(task_row).model_dump(),
            })
        await _maybe_update_run_status(run_id, manager, _run_to_response)

    elif et == EventType.stats:
        # Store stats snapshot without touching heartbeat/progress
        task_row = await db.get_task(task_id)
        if task_row:
            await db.update_task_heartbeat(
                task_id,
                task_row.get("completed_orders", 0),
                task_row.get("total_orders") or 0,
                task_row.get("progress_pct", 0.0),
                event.stats,
            )
            task_row = await db.get_task(task_id)
            await manager.broadcast({
                "type": "task_update",
                "data": _task_to_response(task_row).model_dump(),
            })

    elif et == EventType.task_completed:
        await db.update_task_status(
            task_id, "complete",
            completed_orders=event.completed_orders,
            total_orders=event.total_orders,
            force_progress_100=True,  # Force progress to 100% on completion
        )
        task_row = await db.get_task(task_id)
        if task_row:
            await manager.broadcast({
                "type": "task_update",
                "data": _task_to_response(task_row).model_dump(),
            })
        await _maybe_update_run_status(run_id, manager, _run_to_response)

    elif et == EventType.task_failed:
        await db.update_task_status(
            task_id, "error",
            completed_orders=event.completed_orders,
            total_orders=event.total_orders,
            error_message=event.error,
        )
        task_row = await db.get_task(task_id)
        if task_row:
            await manager.broadcast({
                "type": "task_update",
                "data": _task_to_response(task_row).model_dump(),
            })
        await _maybe_update_run_status(run_id, manager, _run_to_response)


async def _maybe_update_run_status(run_id: str, manager: Any,
                                   _run_to_response: Any) -> None:
    """Derive and persist run status from child task states."""
    tasks = await db.get_all_tasks(run_id=run_id)
    if not tasks:
        return
    statuses = {t["status"] for t in tasks}
    if statuses == {"complete"}:
        new_status = "complete"
    elif "error" in statuses and not statuses & {"active", "stale"}:
        new_status = "error"
    elif "stale" in statuses and "active" not in statuses:
        new_status = "stale"
    else:
        new_status = "active"
    await db.update_run_status(run_id, new_status)
    run_row = await db.get_run(run_id)
    if run_row:
        all_tasks = await db.get_all_tasks()
        await manager.broadcast({
            "type": "run_update",
            "data": _run_to_response(run_row, all_tasks).model_dump(),
        })
