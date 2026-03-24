"""FastAPI monitor server entry point."""

from __future__ import annotations
import asyncio
import logging
import os
from datetime import datetime

import uvicorn
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from monitor import db
from monitor.router import events as events_router
from monitor.router import ws as ws_router

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

MONITOR_PORT             = int(os.environ.get("MONITOR_PORT", 8765))
MONITOR_HEARTBEAT_TIMEOUT = int(os.environ.get("MONITOR_HEARTBEAT_TIMEOUT", 30))
_STATIC_DIR              = os.path.join(os.path.dirname(__file__), "..", "monitor-ui", "dist")

app = FastAPI(title="Monitor Server")

# ---------------------------------------------------------------------------
# Routers
# ---------------------------------------------------------------------------

app.include_router(events_router.router)
app.include_router(ws_router.router)


@app.get("/health")
async def health() -> dict:
    return {"status": "ok"}


# ---------------------------------------------------------------------------
# Startup / shutdown
# ---------------------------------------------------------------------------

@app.on_event("startup")
async def startup() -> None:
    await db.init_db()
    await db.rebuild_state_from_events()
    asyncio.create_task(_heartbeat_watchdog())
    logger.info("Monitor server ready on port %d", MONITOR_PORT)
    # Mount static files after startup so missing dist/ doesn't crash at import
    _try_mount_static()


def _try_mount_static() -> None:
    if os.path.isdir(_STATIC_DIR):
        app.mount("/", StaticFiles(directory=_STATIC_DIR, html=True), name="static")
        logger.info("Serving frontend from %s", _STATIC_DIR)
    else:
        logger.warning(
            "Frontend dist not found at %s — run `cd monitor-ui && npm run build` first",
            _STATIC_DIR,
        )


# ---------------------------------------------------------------------------
# Heartbeat watchdog (T015)
# ---------------------------------------------------------------------------

async def _heartbeat_watchdog() -> None:
    """Mark tasks stale when no heartbeat received within MONITOR_HEARTBEAT_TIMEOUT."""
    from monitor.router.ws import manager, _task_to_response, _run_to_response
    from monitor.router.events import _maybe_update_run_status

    while True:
        await asyncio.sleep(10)
        try:
            tasks = await db.get_all_tasks(status="active")
            now = datetime.now()
            for task in tasks:
                hb = task.get("last_heartbeat_at")
                if hb is None:
                    continue
                try:
                    last = datetime.fromisoformat(hb)
                except ValueError:
                    continue
                if (now - last).total_seconds() > MONITOR_HEARTBEAT_TIMEOUT:
                    await db.update_task_status(task["task_id"], "stale")
                    task_row = await db.get_task(task["task_id"])
                    if task_row:
                        await manager.broadcast({
                            "type": "task_update",
                            "data": _task_to_response(task_row).model_dump(),
                        })
                    await _maybe_update_run_status(
                        task["run_id"], manager, _run_to_response
                    )
        except Exception as exc:
            logger.exception("Watchdog error: %s", exc)


# ---------------------------------------------------------------------------
# Additional routers (runs + tasks)
# ---------------------------------------------------------------------------

from monitor.router import runs as runs_router      # noqa: E402
from monitor.router import tasks as tasks_router    # noqa: E402
from monitor.router import analysis as analysis_router  # noqa: E402

app.include_router(runs_router.router)
app.include_router(tasks_router.router)
app.include_router(analysis_router.router)


# ---------------------------------------------------------------------------
# __main__
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    uvicorn.run(
        "monitor.server:app",
        host="0.0.0.0",
        port=MONITOR_PORT,
        reload=False,
        log_level="info",
    )
