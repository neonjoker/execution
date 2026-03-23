# Research: Runtime Monitoring Dashboard

**Feature**: 001-runtime-monitor-dashboard
**Date**: 2026-03-23
**Phase**: 0 — Unknowns resolved

---

## Decision 1 — Python backend package selection

**Decision**: FastAPI + uvicorn[standard] + pydantic + aiosqlite

**Rationale**: FastAPI is the user's specified choice. It provides native async WebSocket
support via `websockets` (bundled with `uvicorn[standard]`). Pydantic v2 is already a
FastAPI dependency and handles both event schema validation and SQLite row serialization.
`aiosqlite` provides non-blocking SQLite access compatible with FastAPI's async event
loop. All four packages can be pip-installed into the existing `../optimal_execution/.venv/`
without conflicts with `hft_py`'s typical dependencies (numpy, pandas, pyyaml).

**Alternatives considered**:
- Flask + flask-socketio: synchronous by default; WebSocket support requires gevent
  or eventlet which have Windows compatibility issues.
- Django Channels: heavyweight for a local monitoring tool; adds a Redis dependency
  for channel layer.
- Raw asyncio + websockets: more boilerplate; FastAPI provides cleaner routing.

---

## Decision 2 — WebSocket fan-out pattern (browser push updates)

**Decision**: `ConnectionManager` singleton with an `asyncio.Queue` per connected client.
The event ingestion endpoint (POST /api/events) calls `manager.broadcast(payload)`,
which puts the payload into each connected client's queue. A per-client asyncio task
reads from the queue and sends via WebSocket.

**Rationale**: This is the canonical FastAPI WebSocket pattern. It avoids blocking the
ingestion endpoint while broadcasting to multiple clients. Using per-client queues instead
of direct `send_json()` in a loop handles slow/disconnected clients gracefully (the queue
drops or the client's task catches the disconnect and removes itself from the manager).

**Alternatives considered**:
- `asyncio.gather(*[ws.send_json(msg) for ws in clients])`: simpler but one slow client
  blocks all others.
- Redis pub/sub: overkill for a local tool with ≤16 workers.
- Server-Sent Events (SSE): unidirectional, simpler, but the user specified WebSocket first
  with HTTP polling as fallback.

---

## Decision 3 — Monitor client: fire-and-forget pattern

**Decision**: `MonitorClient` uses a background daemon thread with a `queue.Queue`. The
strategy calls `client.heartbeat(...)` which puts a message on the queue and returns
immediately. A daemon thread dequeues and sends HTTP POST requests to the monitor server.
If the server is unreachable, the exception is silently swallowed and the event is dropped.
If the queue fills (bounded to 256 items), old items are dropped from the front.

**Rationale**: Strategy execution must not be affected by monitoring. The background thread
approach is the simplest pattern that:
1. Returns immediately from any `MonitorClient` call
2. Requires no asyncio in the strategy (which uses synchronous hft_py callbacks)
3. Works across all Python versions in the venv without additional dependencies
4. Fails silently when the monitor server is not running

**Alternatives considered**:
- `asyncio.run_in_executor`: requires the strategy to have an event loop, which it doesn't.
- `subprocess`: too heavy for every event emission.
- File-based events (write JSON to disk, server tails the file): adds filesystem coupling;
  the user specified structured runtime events over network transport.

**Key detail**: `MonitorClient` checks `MONITOR_SERVER_URL` env var at construction time.
If the env var is absent, the client becomes a no-op. This means the monitoring system is
completely opt-in — strategies run unchanged when no monitor server is present.

---

## Decision 4 — Context propagation from run_backtest.py to child workers

**Decision**: `run_backtest.py` generates a `run_id` at startup, then passes
`MONITOR_RUN_ID` and `MONITOR_SERVER_URL` as environment variables in the `env` parameter
of `subprocess.run()`. Each worker subprocess reads these at `MonitorClient` initialization.

**Rationale**: `run_backtest.py` uses `subprocess.run()` (not `multiprocessing`), so child
processes inherit a copy of the environment. Injecting env vars into the `env` dict is the
standard approach and requires no changes to the strategy CLI interface. The `worker_index`
is derived from the date position in the date list.

```python
# In run_backtest.py (illustrative):
import uuid, os
run_id = f"run_{uuid.uuid4().hex[:8]}"
env = os.environ.copy()
env["MONITOR_RUN_ID"] = run_id
env["MONITOR_SERVER_URL"] = "http://localhost:8765"
subprocess.run(cmd, env=env, ...)
```

**Alternatives considered**:
- CLI arguments (--monitor-run-id): requires changing the strategy's argparse interface.
- Shared file: adds filesystem coupling and race conditions for concurrent workers.
- Named pipe / socket: complex on Windows.

---

## Decision 5 — A-share trading session timeline

**Decision**: The progress calculator uses these session boundaries (China A-share):
- Morning session: 09:30 – 11:30 (120 trading minutes)
- Afternoon session: 13:00 – 14:57 (117 trading minutes, matching `twap_strategy.py`)
- Total: 237 trading minutes

**Progress formula (timeline-derived)**:
```
elapsed_trading_minutes = (trading minutes elapsed in current session)
progress_pct_timeline = elapsed_trading_minutes / 237
```

The midday break 11:30 – 13:00 is NOT counted. If the current time is in the break,
progress is pinned at the value it had at 11:30.

**Override**: If the strategy emits an explicit `progress_pct` field in a `progress` or
`heartbeat` event, that value takes precedence over the timeline-derived calculation.
This allows strategies with non-uniform pacing (VWAP-weighted) to report accurate progress.

**Rationale**: The README and `twap_strategy.py` both use `po.trading_seconds()` which
excludes 11:30–13:00. Using the same boundary ensures consistency. The 14:57 cutoff (not
15:00) matches the strategy's tail-phase deadline.

---

## Decision 6 — SQLite schema and session isolation

**Decision**: Monitoring DB at `monitor/monitor.db` (configurable via `MONITOR_DB_PATH`
env var). Three tables: `runs`, `tasks`, `events`. The `events` table is append-only.
The DB is NOT located under `db_path/` (which is for strategy per-process DBs) and is
NOT in `results/{version}/` (which is for backtest outputs).

**Rationale**: Keeping the monitoring DB completely separate from strategy DBs avoids any
risk of interfering with per-process DB isolation. The monitoring DB is created fresh each
time the monitor server starts (or reused if it already exists — controlled by a startup
flag). Session-scoped: data is not persisted between monitoring server restarts in v1.

**Alternatives considered**:
- In-memory dict (no SQLite): loses ability to reconstruct state when dashboard server
  starts mid-run (FR-013).
- Shared strategy DB: violates per-process isolation requirement.
- PostgreSQL / Redis: overkill for a local single-user monitoring tool.

---

## Decision 7 — Frontend serving strategy

**Decision**: FastAPI serves the built Vite+React bundle as static files at the root
route (`/`). The API is mounted at `/api/` and WebSocket at `/ws`. This means a single
process (the monitor server) serves both the API and the dashboard UI. No separate
web server or proxy is needed for local use.

**Build-time**: `npm run build` in `monitor-ui/` produces `monitor-ui/dist/`. FastAPI
mounts this directory as a `StaticFiles` app. During development, `vite dev` proxies
API calls to FastAPI.

**Rationale**: Minimizes operational complexity. The researcher starts one process
(`python -m monitor.server`) and opens `http://localhost:8765` to get the full
dashboard.

---

## Decision 8 — twap_strategy.py integration approach

**Decision**: Add a `MonitorClient` instance to `TwapStrategy.__init__`. Emit events at
five points:
1. `on_start` (or equivalent): emit `task_started` with pid, date, version, total orders
2. `on_timer` heartbeat block: emit `heartbeat` with `completed`, `total`, progress stats
3. Order completion callback: emit `progress` (optional, for more granular updates)
4. `on_stop`: emit `task_completed` with final stats
5. Exception handler in `on_timer`: emit `task_failed` on unrecoverable errors

The `MonitorClient` is constructed with `run_id=os.getenv("MONITOR_RUN_ID")` and
`server_url=os.getenv("MONITOR_SERVER_URL")`. If both env vars are absent (normal
backtest without monitoring), `MonitorClient` becomes a no-op and the strategy is
completely unaffected.

**Key constraint**: All `MonitorClient` calls must be fire-and-forget and must not raise
exceptions into the strategy callback. This is guaranteed by the background-thread design.
