"""WebSocket connection manager and /ws endpoint."""

from __future__ import annotations
import json
import logging
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

logger = logging.getLogger(__name__)

router = APIRouter()


class ConnectionManager:
    def __init__(self) -> None:
        self._clients: list[WebSocket] = []

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        self._clients.append(ws)
        logger.debug("WS client connected, total=%d", len(self._clients))

    def disconnect(self, ws: WebSocket) -> None:
        self._clients = [c for c in self._clients if c is not ws]
        logger.debug("WS client disconnected, total=%d", len(self._clients))

    async def broadcast(self, payload: dict) -> None:
        dead: list[WebSocket] = []
        for ws in list(self._clients):
            try:
                await ws.send_text(json.dumps(payload))
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.disconnect(ws)


manager = ConnectionManager()


@router.websocket("/ws")
async def websocket_endpoint(ws: WebSocket) -> None:
    # Import here to avoid circular imports at module load time
    from monitor import db as _db
    from monitor.models import RunResponse, TaskResponse

    await manager.connect(ws)
    try:
        # Send initial snapshot
        runs_raw = await _db.get_all_runs()
        tasks_raw = await _db.get_all_tasks()

        runs = [_run_to_response(r, tasks_raw) for r in runs_raw]
        tasks = [_task_to_response(t) for t in tasks_raw]

        snapshot = {
            "type": "snapshot",
            "data": {
                "runs":  [r.model_dump() for r in runs],
                "tasks": [t.model_dump() for t in tasks],
            },
        }
        import json as _json
        await ws.send_text(_json.dumps(snapshot))

        # Keep alive — just drain incoming messages
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        manager.disconnect(ws)


# ---------------------------------------------------------------------------
# Internal helpers (shared with other routers via import)
# ---------------------------------------------------------------------------

def _task_to_response(t: dict) -> "TaskResponse":
    from monitor.models import TaskResponse
    import json as _json
    snap = t.get("stats_snapshot")
    if isinstance(snap, str):
        try:
            snap = _json.loads(snap)
        except Exception:
            snap = None
    return TaskResponse(
        task_id=t["task_id"],
        run_id=t["run_id"],
        pid=t["pid"],
        trade_date=t["trade_date"],
        worker_index=t.get("worker_index"),
        status=t["status"],
        last_heartbeat_at=t.get("last_heartbeat_at"),
        progress_pct=t.get("progress_pct", 0.0),
        completed_orders=t.get("completed_orders", 0),
        total_orders=t.get("total_orders"),
        stats_snapshot=snap,
        started_at=t["started_at"],
        completed_at=t.get("completed_at"),
        error_message=t.get("error_message"),
    )


def _run_to_response(r: dict, all_tasks: list[dict]) -> "RunResponse":
    from monitor.models import RunResponse
    run_tasks = [t for t in all_tasks if t["run_id"] == r["run_id"]]
    active_count   = sum(1 for t in run_tasks if t["status"] == "active")
    complete_count = sum(1 for t in run_tasks if t["status"] == "complete")
    return RunResponse(
        run_id=r["run_id"],
        template_name=r["template_name"],
        version=r["version"],
        codename=r.get("codename"),
        orders_tag=r.get("orders_tag"),
        status=r["status"],
        created_at=r["created_at"],
        updated_at=r["updated_at"],
        task_count=len(run_tasks),
        active_task_count=active_count,
        complete_task_count=complete_count,
    )
