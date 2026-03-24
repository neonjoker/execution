"""SQLite database layer using aiosqlite."""

from __future__ import annotations
import json
import logging
import os
from datetime import datetime, timezone
from typing import Optional

import aiosqlite

logger = logging.getLogger(__name__)

DB_PATH = os.environ.get("MONITOR_DB_PATH", "monitor/monitor.db")

# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------

_DDL = """
CREATE TABLE IF NOT EXISTS runs (
    run_id        TEXT PRIMARY KEY,
    template_name TEXT NOT NULL,
    version       TEXT NOT NULL,
    codename      TEXT,
    orders_tag    TEXT,
    status        TEXT NOT NULL DEFAULT 'active',
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tasks (
    task_id           TEXT PRIMARY KEY,
    run_id            TEXT NOT NULL REFERENCES runs(run_id),
    pid               INTEGER NOT NULL,
    trade_date        TEXT NOT NULL,
    worker_index      INTEGER,
    status            TEXT NOT NULL DEFAULT 'active',
    last_heartbeat_at TEXT,
    progress_pct      REAL NOT NULL DEFAULT 0.0,
    completed_orders  INTEGER NOT NULL DEFAULT 0,
    total_orders      INTEGER,
    stats_snapshot    TEXT,
    started_at        TEXT NOT NULL,
    completed_at      TEXT,
    error_message     TEXT
);

CREATE TABLE IF NOT EXISTS events (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id       TEXT NOT NULL REFERENCES tasks(task_id),
    run_id        TEXT NOT NULL,
    event_type    TEXT NOT NULL,
    received_at   TEXT NOT NULL,
    strategy_time TEXT,
    payload       TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_events_task ON events(task_id);
CREATE INDEX IF NOT EXISTS idx_events_run  ON events(run_id);
CREATE INDEX IF NOT EXISTS idx_tasks_run   ON tasks(run_id);
"""


def _now_iso() -> str:
    return datetime.now().strftime("%Y-%m-%dT%H:%M:%S.%f")


# ---------------------------------------------------------------------------
# Lifecycle
# ---------------------------------------------------------------------------

async def init_db() -> None:
    os.makedirs(os.path.dirname(DB_PATH) if os.path.dirname(DB_PATH) else ".", exist_ok=True)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.executescript(_DDL)
        await db.commit()
    logger.info("DB initialised at %s", DB_PATH)


# ---------------------------------------------------------------------------
# Run helpers
# ---------------------------------------------------------------------------

async def upsert_run(run_id: str, template_name: str, version: str,
                     codename: Optional[str] = None,
                     orders_tag: Optional[str] = None) -> None:
    now = _now_iso()
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """INSERT INTO runs (run_id, template_name, version, codename, orders_tag,
               status, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, 'active', ?, ?)
               ON CONFLICT(run_id) DO UPDATE SET
                   updated_at = excluded.updated_at""",
            (run_id, template_name, version, codename, orders_tag, now, now),
        )
        await db.commit()


async def update_run_status(run_id: str, status: str) -> None:
    now = _now_iso()
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE runs SET status=?, updated_at=? WHERE run_id=?",
            (status, now, run_id),
        )
        await db.commit()


async def get_all_runs() -> list[dict]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM runs ORDER BY created_at DESC"
        ) as cur:
            rows = await cur.fetchall()
    return [dict(r) for r in rows]


async def get_run(run_id: str) -> Optional[dict]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM runs WHERE run_id=?", (run_id,)) as cur:
            row = await cur.fetchone()
    return dict(row) if row else None


# ---------------------------------------------------------------------------
# Task helpers
# ---------------------------------------------------------------------------

async def upsert_task(task_id: str, run_id: str, pid: int, trade_date: str,
                      worker_index: Optional[int], total_orders: Optional[int]) -> None:
    now = _now_iso()
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """INSERT INTO tasks (task_id, run_id, pid, trade_date, worker_index,
               status, progress_pct, completed_orders, total_orders, started_at)
               VALUES (?, ?, ?, ?, ?, 'active', 0.0, 0, ?, ?)
               ON CONFLICT(task_id) DO NOTHING""",
            (task_id, run_id, pid, trade_date, worker_index, total_orders, now),
        )
        await db.commit()


async def update_task_heartbeat(task_id: str, completed_orders: int,
                                total_orders: int, progress_pct: float,
                                stats_snapshot: Optional[dict] = None) -> None:
    now = _now_iso()
    stats_json = json.dumps(stats_snapshot) if stats_snapshot is not None else None
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """UPDATE tasks SET
               last_heartbeat_at=?, completed_orders=?, total_orders=?,
               progress_pct=?, stats_snapshot=COALESCE(?, stats_snapshot),
               status=CASE WHEN status='stale' THEN 'active' ELSE status END
               WHERE task_id=?""",
            (now, completed_orders, total_orders, progress_pct, stats_json, task_id),
        )
        await db.commit()


async def update_task_status(task_id: str, status: str,
                             completed_orders: Optional[int] = None,
                             total_orders: Optional[int] = None,
                             error_message: Optional[str] = None,
                             force_progress_100: bool = False) -> None:
    now = _now_iso()
    async with aiosqlite.connect(DB_PATH) as db:
        if status in ("complete", "error"):
            if force_progress_100:
                # Force progress to 100% when task is marked complete
                await db.execute(
                    """UPDATE tasks SET status=?, completed_at=?,
                       completed_orders=COALESCE(?, completed_orders),
                       total_orders=COALESCE(?, total_orders),
                       error_message=COALESCE(?, error_message),
                       progress_pct=100.0
                       WHERE task_id=?""",
                    (status, now, completed_orders, total_orders, error_message, task_id),
                )
            else:
                await db.execute(
                    """UPDATE tasks SET status=?, completed_at=?,
                       completed_orders=COALESCE(?, completed_orders),
                       total_orders=COALESCE(?, total_orders),
                       error_message=COALESCE(?, error_message)
                       WHERE task_id=?""",
                    (status, now, completed_orders, total_orders, error_message, task_id),
                )
        else:
            await db.execute(
                "UPDATE tasks SET status=? WHERE task_id=?",
                (status, task_id),
            )
        await db.commit()


async def get_all_tasks(run_id: Optional[str] = None,
                        status: Optional[str] = None) -> list[dict]:
    clauses = []
    params: list = []
    if run_id:
        clauses.append("run_id=?")
        params.append(run_id)
    if status:
        clauses.append("status=?")
        params.append(status)
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(f"SELECT * FROM tasks {where} ORDER BY started_at", params) as cur:
            rows = await cur.fetchall()
    return [dict(r) for r in rows]


async def get_task(task_id: str) -> Optional[dict]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM tasks WHERE task_id=?", (task_id,)) as cur:
            row = await cur.fetchone()
    return dict(row) if row else None


# ---------------------------------------------------------------------------
# Event helpers
# ---------------------------------------------------------------------------

async def insert_event(task_id: str, run_id: str, event_type: str,
                       strategy_time: Optional[str], payload: dict) -> None:
    now = _now_iso()
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """INSERT INTO events (task_id, run_id, event_type, received_at, strategy_time, payload)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (task_id, run_id, event_type, now, strategy_time, json.dumps(payload)),
        )
        await db.commit()


async def get_task_events(task_id: str, limit: int = 50, offset: int = 0,
                          event_type: Optional[str] = None) -> list[dict]:
    clauses = ["task_id=?"]
    params: list = [task_id]
    if event_type:
        clauses.append("event_type=?")
        params.append(event_type)
    where = "WHERE " + " AND ".join(clauses)
    params += [limit, offset]
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            f"SELECT * FROM events {where} ORDER BY id DESC LIMIT ? OFFSET ?", params
        ) as cur:
            rows = await cur.fetchall()
    result = []
    for r in rows:
        d = dict(r)
        d["payload"] = json.loads(d["payload"])
        result.append(d)
    return result


async def count_task_events(task_id: str, event_type: Optional[str] = None) -> int:
    clauses = ["task_id=?"]
    params: list = [task_id]
    if event_type:
        clauses.append("event_type=?")
        params.append(event_type)
    where = "WHERE " + " AND ".join(clauses)
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(f"SELECT COUNT(*) FROM events {where}", params) as cur:
            row = await cur.fetchone()
    return row[0] if row else 0


# ---------------------------------------------------------------------------
# Delete helpers (for cleanup)
# ---------------------------------------------------------------------------

async def delete_run(run_id: str) -> int:
    """Delete a run and all its associated tasks and events. Returns deleted task count."""
    async with aiosqlite.connect(DB_PATH) as db:
        # First get count of tasks to be deleted
        cur = await db.execute("SELECT COUNT(*) FROM tasks WHERE run_id=?", (run_id,))
        task_count = (await cur.fetchone())[0]
        await cur.close()

        # Delete events for all tasks in this run
        await db.execute("DELETE FROM events WHERE run_id=?", (run_id,))

        # Delete tasks
        await db.execute("DELETE FROM tasks WHERE run_id=?", (run_id,))

        # Delete run
        await db.execute("DELETE FROM runs WHERE run_id=?", (run_id,))

        await db.commit()
    return task_count


async def delete_runs(run_ids: list[str]) -> int:
    """Delete multiple runs. Returns total deleted task count."""
    total_deleted = 0
    for run_id in run_ids:
        total_deleted += await delete_run(run_id)
    return total_deleted


# ---------------------------------------------------------------------------
# State reconstruction (FR-013)
# ---------------------------------------------------------------------------

async def rebuild_state_from_events() -> None:
    """Replay events table to ensure runs/tasks reflect persisted history."""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM events ORDER BY id ASC"
        ) as cur:
            events = await cur.fetchall()

    for ev in events:
        try:
            payload = json.loads(ev["payload"])
            et = ev["event_type"]
            task_id = ev["task_id"]
            run_id = ev["run_id"]

            if et == "task_started":
                await upsert_run(
                    run_id,
                    payload.get("template_name", "unknown"),
                    payload.get("version", "unknown"),
                    payload.get("codename"),
                    payload.get("orders_tag"),
                )
                await upsert_task(
                    task_id, run_id,
                    payload.get("pid", 0),
                    payload.get("trade_date", ""),
                    payload.get("worker_index"),
                    payload.get("total_orders"),
                )
            elif et in ("heartbeat", "progress"):
                completed = payload.get("completed_orders", 0)
                total = payload.get("total_orders", 0)
                pct = payload.get("progress_pct") or 0.0
                await update_task_heartbeat(task_id, completed, total, pct)
            elif et == "task_completed":
                await update_task_status(
                    task_id, "complete",
                    completed_orders=payload.get("completed_orders"),
                    total_orders=payload.get("total_orders"),
                )
            elif et == "task_failed":
                await update_task_status(
                    task_id, "error",
                    error_message=payload.get("error"),
                    completed_orders=payload.get("completed_orders"),
                    total_orders=payload.get("total_orders"),
                )
        except Exception as e:
            logger.warning("rebuild_state_from_events: skipping event id=%s: %s", ev["id"], e)

    logger.info("State rebuilt from %d events", len(events))
