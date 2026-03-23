---

description: "Task list for Runtime Monitoring Dashboard"
---

# Tasks: Runtime Monitoring Dashboard

**Input**: Design documents from `/specs/001-runtime-monitor-dashboard/`
**Prerequisites**: plan.md ✅, spec.md ✅, research.md ✅, data-model.md ✅, contracts/ ✅, quickstart.md ✅

**Organization**: Tasks grouped by user story to enable independent implementation and testing.

## Format: `[ID] [P?] [Story?] Description`

- **[P]**: Can run in parallel (different files, no shared dependencies)
- **[Story]**: User story this task belongs to (US1–US4)
- All file paths are relative to `D:/GTHT/execution/`

---

## Phase 1: Setup

**Purpose**: Create directory structure, install dependencies, initialize projects.

- [X] T001 Create `monitor/` Python package directory with `monitor/__init__.py`
- [X] T002 [P] Create `monitor/router/` sub-package with `monitor/router/__init__.py`
- [X] T003 [P] Create `monitor/compat/` sub-package with `monitor/compat/__init__.py`
- [X] T004 Create `monitor-ui/` Vite+React+TypeScript project via `npm create vite@latest monitor-ui -- --template react-ts`; verify `monitor-ui/package.json` exists
- [X] T005 [P] Create `requirements-monitor.txt` at repository root listing: `fastapi`, `uvicorn[standard]`, `pydantic>=2`, `aiosqlite`
- [ ] T006 Install monitor backend dependencies into the venv: `D:/GTHT/optimal_execution/.venv/Scripts/pip install -r requirements-monitor.txt`

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Core infrastructure required by all user stories — event schema, database, WebSocket manager, and progress calculator. No user story work begins until this phase is complete.

- [X] T007 Implement Pydantic event schemas in `monitor/events.py`: define `EventType` enum and dataclasses `TaskStartedEvent`, `HeartbeatEvent`, `ProgressEvent`, `StatsEvent`, `TaskCompletedEvent`, `TaskFailedEvent`, each with common fields (`event_type`, `task_id`, `run_id`, `timestamp`) plus type-specific fields from `contracts/event-schema.md`
- [X] T008 [P] Implement Pydantic response models in `monitor/models.py`: `RunResponse`, `TaskResponse`, `EventRecord`, `DashboardUpdate` — field definitions from `data-model.md`
- [X] T009 Implement SQLite database layer in `monitor/db.py`: async setup using `aiosqlite`, `init_db()` that creates `runs`, `tasks`, `events` tables per DDL in `data-model.md`; helper functions `upsert_run()`, `upsert_task()`, `insert_event()`, `get_all_runs()`, `get_all_tasks()`, `get_task_events(task_id, limit, offset)`; event-log replay function `rebuild_state_from_events()` for FR-013
- [X] T010 [P] Implement trading-session progress calculator in `monitor/progress.py`: `calc_progress_pct(strategy_time: datetime, explicit_pct: float | None) -> float` — if `explicit_pct` is not None return it; otherwise compute timeline-based value using A-share sessions (09:30–11:30 = 120 min, 13:00–14:57 = 117 min, total 237 min) with midday break pinned at 120/237×100; times outside session return 0.0 or 100.0 as appropriate
- [X] T011 Implement WebSocket connection manager in `monitor/router/ws.py`: `ConnectionManager` class with `connect(ws)`, `disconnect(ws)`, `broadcast(payload: dict)` methods; `broadcast` iterates connected clients in try/except removing dead connections; mount at `WS /ws`; on connect immediately send a `{"type": "snapshot", "data": {...}}` message with current runs and tasks from DB
- [X] T012 [P] Implement event ingestion router in `monitor/router/events.py`: `POST /api/events` — validate incoming JSON against `events.py` union type, persist to `events` table, update `runs`/`tasks` table state, trigger `ConnectionManager.broadcast()` with a `task_update` or `run_update` WebSocket message; return `202 Accepted` immediately; swallow and log schema validation errors without 5xx
- [X] T013 [P] Implement health check and static file mounting in `monitor/server.py`: create `FastAPI` app; mount `POST /api/events`, `GET /health → {"status": "ok"}`; mount `monitor-ui/dist/` as `StaticFiles` at `/` with `html=True`; add startup hook that calls `init_db()` and `rebuild_state_from_events()`; `__main__` block runs `uvicorn` on `MONITOR_PORT` (default 8765)

**Checkpoint**: Foundation ready. Event ingestion pipeline and DB exist. User story phases can now proceed.

---

## Phase 3: User Story 1 — Live Run Visibility (Priority: P1) 🎯 MVP

**Goal**: Active and recently completed strategy runs are visible in the dashboard with per-process heartbeat health and stale detection.

**Independent Test**: Start monitor server. Launch two `twap_strategy.py` processes with `MONITOR_SERVER_URL` set. Open `http://localhost:8765`. Confirm two rows appear with correct version/date/tag and a green heartbeat badge. Stop one process. Wait 35 seconds. Confirm the stopped row turns stale. Stop the other. Confirm it transitions to complete.

### Implementation for User Story 1

- [X] T014 [US1] Implement runs REST router in `monitor/router/runs.py`: `GET /api/runs` returns `{"runs": [RunResponse, ...]}` ordered by `created_at` desc; `GET /api/runs/{run_id}` returns single `RunResponse` with nested `tasks` array; return `404` if not found; register router on the FastAPI app in `monitor/server.py`
- [X] T015 [P] [US1] Implement heartbeat staleness watchdog in `monitor/server.py`: asyncio background task started on app startup; runs every 10 seconds; for each task in `active` state, if `now − last_heartbeat_at > MONITOR_HEARTBEAT_TIMEOUT` (default 30 s, env var), set task status to `stale`, update DB, broadcast `task_update` via `ConnectionManager`; if a new heartbeat arrives for a stale task, revert to `active`
- [X] T016 [P] [US1] Implement `MonitorClient` in `monitor/client.py`: constructor reads `MONITOR_SERVER_URL` and `MONITOR_RUN_ID` env vars; if `MONITOR_SERVER_URL` absent, all methods are no-ops; otherwise starts a daemon background thread draining a bounded `queue.Queue(maxsize=256)`; thread sends HTTP POST to `{server_url}/api/events` for each queued item; exceptions caught silently; implement methods `task_started(pid, trade_date, version, template_name, **kwargs)`, `heartbeat(completed_orders, total_orders, **kwargs)`, `progress(completed_orders, total_orders, progress_pct)`, `stats(stats_dict)`, `task_completed(completed_orders, total_orders, **kwargs)`, `task_failed(error, **kwargs)`; each method constructs the appropriate event dict per `contracts/event-schema.md` and enqueues it
- [X] T017 [US1] Integrate `MonitorClient` into `twap_strategy.py`: in `TwapStrategy.__init__`, after parent orders are loaded, instantiate `MonitorClient` and call `client.task_started(pid=os.getpid(), trade_date=self.date_str, version=version, template_name='twap_strategy', total_orders=len(self.parent_orders))`; in the `on_timer` heartbeat block (lines ~390–406), call `client.heartbeat(completed_orders=completed, total_orders=len(self.parent_orders), pending_child_orders=pending, total_filled_volume=total_filled, total_volume=total_vol, trade_count=len(self.trade_log))`; in shutdown/cleanup call `client.task_completed()`; in the outermost exception handler call `client.task_failed(error=str(e))`
- [X] T018 [US1] Build React dashboard page skeleton in `monitor-ui/src/pages/Dashboard.tsx`: functional component that connects to `ws://localhost:8765/ws` on mount using `monitor-ui/src/services/ws.ts`; stores `runs` and `tasks` in state; renders `<RunTable runs={runs} tasks={tasks} />`; falls back to HTTP polling (`GET /api/runs`, `GET /api/tasks`) if WebSocket unavailable
- [X] T019 [P] [US1] Implement `monitor-ui/src/services/ws.ts`: exports `createWsConnection(url, onSnapshot, onUpdate)` that opens a WebSocket, handles `snapshot`/`task_update`/`run_update`/`task_added`/`run_added` message types, calls appropriate callbacks; implements exponential backoff reconnect (1 s, 2 s, 4 s, max 30 s)
- [X] T020 [P] [US1] Implement `monitor-ui/src/services/api.ts`: exports `fetchRuns(): Promise<Run[]>` and `fetchTasks(runId?: string): Promise<Task[]>` using `fetch` against `/api/`; used as polling fallback when WebSocket is unavailable
- [X] T021 [P] [US1] Implement `monitor-ui/src/components/HeartbeatBadge.tsx`: displays a coloured badge given a task's `status` and `last_heartbeat_at`; green = `active` + heartbeat within last 30 s; yellow = `stale`; grey = `complete`; red = `error`; accepts `status: string` and `lastHeartbeatAt: string | null` as props
- [X] T022 [US1] Implement `monitor-ui/src/components/RunTable.tsx`: renders a table of runs; each run row shows `run_id` (short), `template_name`, `version`, `orders_tag`, run `status`, and `created_at`; expands to show child `TaskRow` components; accepts `runs: Run[]` and `tasks: Task[]` as props
- [X] T023 [P] [US1] Implement `monitor-ui/src/components/TaskRow.tsx`: renders one row per task inside a run; columns: trade date, worker index, PID, `<HeartbeatBadge>`, progress bar (`progress_pct`), completed/total orders, last heartbeat time; accepts `task: Task` as prop
- [X] T024 [US1] Wire up React Router in `monitor-ui/src/App.tsx`: route `/` → `<Dashboard />`, route `/tasks/:taskId` → `<TaskDetail />` (stub for now); configure `vite.config.ts` to proxy `/api/` and `/ws` to `http://localhost:8765` in dev mode

**Checkpoint**: User Story 1 independently testable — active run rows, heartbeat badges, stale detection all functional.

---

## Phase 4: User Story 2 — Execution Progress Within a Session (Priority: P2)

**Goal**: Per-task progress (completed / total parent orders) updates live during a backtest session.

**Independent Test**: Run a single-date backtest with `MONITOR_SERVER_URL` set. Open dashboard. Observe the completed-order count and progress bar updating after each heartbeat interval (≤60 s). When the run completes, confirm 100% progress and `complete` status.

### Implementation for User Story 2

- [X] T025 [US2] Implement tasks REST router in `monitor/router/tasks.py`: `GET /api/tasks` with optional `?run_id=` and `?status=` query params; `GET /api/tasks/{task_id}` with `recent_events` (50 most recent, newest first); `GET /api/tasks/{task_id}/events` with `?limit=`, `?offset=`, `?event_type=` params; return `404` if task not found; register router in `monitor/server.py`
- [X] T026 [P] [US2] Update event ingestion in `monitor/router/events.py` to compute and persist `progress_pct` on each `heartbeat` or `progress` event: call `progress.calc_progress_pct(strategy_time, payload.get("progress_pct"))` and write result to `tasks.progress_pct`; also update `tasks.completed_orders` and `tasks.total_orders` from event payload; then broadcast updated `TaskResponse`
- [X] T027 [US2] Implement `monitor-ui/src/pages/TaskDetail.tsx`: fetches task data from `GET /api/tasks/{taskId}` and event log from `GET /api/tasks/{taskId}/events`; displays task metadata table (date, version, pid, status, started_at, completed_at); displays a progress bar and completed/total order counts; displays a paginated event log table (event_type, strategy_time, payload preview); subscribes to WebSocket updates for this specific task_id

**Checkpoint**: User Story 2 independently testable — progress bar and order counts update during a live run without manual refresh.

---

## Phase 5: User Story 3 — Strategy Integration Contract (Priority: P3)

**Goal**: A new strategy template using only `MonitorClient` appears in the dashboard without dashboard code changes.

**Independent Test**: Create a minimal stub strategy `monitor_stub.py` that imports `MonitorClient`, emits `task_started`, 3 `heartbeat` events at 2-second intervals, then `task_completed`. Run it alongside `twap_strategy.py`. Confirm both appear as separate tasks in the dashboard. Delete the stub — dashboard code is unchanged.

### Implementation for User Story 3

- [X] T028 [P] [US3] Update `run_backtest.py` to create and propagate monitoring context: at the start of `main()`, generate `run_id = f"run_{uuid.uuid4().hex[:8]}"`; read `MONITOR_SERVER_URL` from env; if set, inject `MONITOR_RUN_ID=run_id` and `MONITOR_SERVER_URL` into the `env` dict passed to each `subprocess.run()` call; pass `worker_index` as `MONITOR_WORKER_INDEX` env var (the index of the date in the sorted date list); the run entry in the DB is auto-created when the first `task_started` event arrives from a child worker
- [X] T029 [US3] Create integration contract documentation file `monitor/INTEGRATION.md`: copy key sections from `specs/001-runtime-monitor-dashboard/contracts/event-schema.md` into this runtime-accessible file; add a minimal worked example showing how to add `MonitorClient` to a new strategy in ~10 lines; add the integration checklist from the contract spec
- [X] T030 [P] [US3] Implement log compatibility adapter in `monitor/compat/log_adapter.py`: function `parse_heartbeat_line(line: str) -> dict | None` that parses `[HeartBeat] HH:MM:SS completed=N/M pending=P filled=F/T trades=C` lines (existing `twap_strategy.py` format) into a partial `HeartbeatEvent`-compatible dict; returns `None` for non-matching lines; document that `task_id` and `run_id` cannot be derived from log lines alone

**Checkpoint**: User Story 3 independently testable — stub strategy demonstrates zero-dashboard-change integration.

---

## Phase 6: User Story 4 — Historical Run Review (Priority: P4)

**Goal**: Completed runs from the current session remain visible with final status and order counts after all workers exit.

**Independent Test**: Run a full 3-date backtest to completion. Stop all workers. Open dashboard. Confirm 3 completed task rows with correct final order counts and `complete` status badges. Verify one run that was artificially killed shows `error` / `stale` status.

### Implementation for User Story 4

- [X] T031 [US4] Add status summary to `monitor-ui/src/pages/Dashboard.tsx`: add a "Completed Runs" section below active runs that shows runs in `complete` / `error` / `stale` state; display final `completed_orders`/`total_orders` for each task; add visual distinction between `complete` (green), `error` (red), and `stale` (amber) rows
- [X] T032 [P] [US4] Implement session persistence across server restart in `monitor/db.py` and `monitor/server.py`: on server startup, `rebuild_state_from_events()` replays the events table to reconstruct in-memory run/task state; this satisfies FR-013 (dashboard reconstructs state if started mid-run); document that session data is retained until `monitor.db` is deleted

**Checkpoint**: User Story 4 independently testable — completed/errored runs retained in session view after all workers exit.

---

## Phase N: Polish & Cross-Cutting Concerns

**Purpose**: End-to-end validation, UI cleanup, and documentation.

- [X] T033 [P] Build production frontend bundle: run `npm run build` in `monitor-ui/`; verify `monitor-ui/dist/index.html` exists; confirm FastAPI serves the bundle at `http://localhost:8765/`
- [X] T034 [P] Add `monitor-ui/src/components/EmptyState.tsx`: render "No active runs" when `runs` array is empty; used in both Dashboard sections to satisfy edge case from spec
- [X] T035 [P] Update `CLAUDE.md` "Commands" section with the monitor server start command and frontend build command per `specs/001-runtime-monitor-dashboard/quickstart.md`
- [X] T036 Perform end-to-end validation per acceptance criteria in `specs/001-runtime-monitor-dashboard/spec.md`: (1) single-date run appears in dashboard within 5 s; (2) multi-worker run shows parent run + all child tasks; (3) stale worker marked within 35 s; (4) completed/incomplete order stats visible; (5) stub strategy integrates without dashboard code changes

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup (Phase 1)**: No dependencies — start immediately
- **Foundational (Phase 2)**: Depends on Phase 1 complete — BLOCKS all user stories
- **US1 (Phase 3)**: Depends on Phase 2 — can start immediately after foundational
- **US2 (Phase 4)**: Depends on Phase 2 + T016 (`MonitorClient`) — adds progress detail to US1 infrastructure
- **US3 (Phase 5)**: Depends on T016 (`MonitorClient`) + T029 (integration doc) — can run alongside US2
- **US4 (Phase 6)**: Depends on US1 complete (run/task state must exist) — adds historical view layer
- **Polish (Phase N)**: Depends on all desired user stories complete

### User Story Dependencies

- **US1 (P1)**: Independent after Phase 2 — delivers core MVP value
- **US2 (P2)**: Requires T016 (`MonitorClient`) from US1; progress display is an enhancement
- **US3 (P3)**: Requires T016 (`MonitorClient`) from US1; can run in parallel with US2
- **US4 (P4)**: Requires US1 complete (run state machinery); adds post-run view

### Within Each Phase

- Foundational tasks: T007–T008 parallelizable (schemas + models), then T009–T010 parallelizable (DB + progress), then T011–T013
- US1 backend (T014–T016) should complete before US1 frontend (T018–T024) to enable integration testing
- React components T019–T023 are all parallelizable (different files)

### Parallel Opportunities

```bash
# Phase 2 parallel group 1 (schemas):
T007  monitor/events.py
T008  monitor/models.py

# Phase 2 parallel group 2 (infrastructure):
T009  monitor/db.py
T010  monitor/progress.py

# Phase 3 (US1) parallel group:
T016  monitor/client.py
T019  monitor-ui/src/services/ws.ts
T020  monitor-ui/src/services/api.ts
T021  monitor-ui/src/components/HeartbeatBadge.tsx
T022  monitor-ui/src/components/RunTable.tsx
T023  monitor-ui/src/components/TaskRow.tsx

# Phase 5 (US3) parallel with Phase 4 (US2):
T025  monitor/router/tasks.py
T028  run_backtest.py (monitoring context)
T029  monitor/INTEGRATION.md
T030  monitor/compat/log_adapter.py
```

---

## Implementation Strategy

### MVP First (User Story 1 Only)

1. Complete Phase 1: Setup
2. Complete Phase 2: Foundational (CRITICAL — blocks everything)
3. Complete Phase 3: User Story 1 (Live Run Visibility)
4. **STOP and VALIDATE**: Start monitor server, run `twap_strategy.py` with env var, open dashboard — confirm live run row, heartbeat badge, stale detection
5. Demo / share if ready

### Incremental Delivery

1. Phase 1 + 2 → Core pipeline ready
2. Phase 3 (US1) → MVP: live visibility for single + multi-worker runs
3. Phase 4 (US2) → Progress bars and order counts updating live
4. Phase 5 (US3) → Integration contract validated; stub strategy works
5. Phase 6 (US4) → Historical run review after session ends
6. Phase N → End-to-end validation + polish

---

## Notes

- All Python tasks use the venv at `D:/GTHT/optimal_execution/.venv/`
- `monitor/client.py` MUST be a no-op when `MONITOR_SERVER_URL` env var is absent — existing backtests run unchanged
- `twap_strategy.py` integration (T017) MUST NOT change any strategy execution behavior
- `run_backtest.py` integration (T028) must be backward-compatible — backtest runs without monitoring when env var absent
- `monitor.db` is NOT in `results/{version}/` and NOT in `db_path/` — full isolation from strategy DBs
- [P] tasks in the same phase = different files, no dependencies — safe to run in parallel
