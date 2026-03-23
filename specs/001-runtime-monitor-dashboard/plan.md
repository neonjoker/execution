# Implementation Plan: Runtime Monitoring Dashboard

**Branch**: `001-runtime-monitor-dashboard` | **Date**: 2026-03-23 | **Spec**: [spec.md](spec.md)
**Input**: Feature specification from `/specs/001-runtime-monitor-dashboard/spec.md`

## Summary

Build a repository-native, observational web dashboard that monitors all running
strategy workers in real time. The backend (FastAPI + SQLite) ingests structured
events emitted by strategies through a shared `MonitorClient` library; a
Vite+React frontend displays active runs, per-process heartbeat health, and
parent-order completion progress. The design ensures zero behavioral impact on
strategy execution and makes the integration path reusable for all future strategy
templates by defining a stable structured-event contract.

## Technical Context

**Language/Version**: Python 3.x (matching `../optimal_execution/.venv/`); Node.js 20+ for frontend build
**Primary Dependencies**: FastAPI, uvicorn, pydantic, aiosqlite (backend); Vite, React 18, TypeScript (frontend)
**Storage**: SQLite — `monitor/monitor.db` (session-scoped; separate from strategy per-process DBs)
**Testing**: pytest (backend unit + integration); Vitest (frontend)
**Target Platform**: Local developer machine / LAN (Windows); browser-accessible dashboard
**Project Type**: Web service (backend) + web application (frontend) + Python client library
**Performance Goals**: Dashboard reflects new events within 5 seconds; supports ≤16 concurrent workers
**Constraints**: Zero behavioral impact on strategies; Python components must run in existing venv;
must not write to `results/{version}/` or `db_path/`
**Scale/Scope**: 1 monitoring session at a time; ≤16 concurrent workers; session-scoped data retention

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

This feature is an **infrastructure spec** (§2 scope: "infrastructure changes that affect backtest
reproducibility or result organization"). Strategy-iteration articles (I, II, III, V, VI, IX) do not
apply to non-strategy infrastructure features. Applicable articles assessed below.

| Article | Gate | Status |
|---------|------|--------|
| I — Baseline-First | N/A — infrastructure feature, not a strategy iteration | ✅ exempt |
| II — Template | N/A — infrastructure feature, not a strategy iteration | ✅ exempt |
| III — Eval Plan | N/A — infrastructure feature, not a strategy iteration | ✅ exempt |
| IV — Environment | Python components (monitor backend, client library) MUST install and run inside `../optimal_execution/.venv/`. FastAPI, uvicorn, pydantic, aiosqlite must be pip-installable there. Node.js frontend is a separate build-time runtime — unavoidable exception tracked below. | ✅ pass (exception justified) |
| V — Versioning | N/A — infrastructure feature, not a strategy iteration | ✅ exempt |
| VI — Archival | N/A — infrastructure feature, not a strategy iteration | ✅ exempt |
| VII — README Rules | The monitoring system MUST NOT write to `results/{version}/`. MUST NOT share or conflict with per-process strategy DBs in `db_path/`. File lookup priority and result storage conventions are fully preserved — monitoring uses a separate `monitor/monitor.db`. | ✅ pass |
| VIII — Future README | No current or anticipated README addition conflicts with this feature. Dashboard is observational only. | ✅ pass |
| IX — Benchmark Delta | N/A — infrastructure feature, not a strategy iteration | ✅ exempt |

> **Complexity Justification**

| Violation | Why Needed | Simpler Alternative Rejected Because |
|-----------|------------|--------------------------------------|
| Node.js runtime for frontend | Browser dashboard requires a JavaScript build tool. Vite+React was specified by the user. | A pure Python HTML dashboard (e.g., Jinja2 templates) would not deliver the React+TypeScript UI specified and would be harder to extend. Node.js is build-time only; the built static files are served by FastAPI. |

## Project Structure

### Documentation (this feature)

```text
specs/001-runtime-monitor-dashboard/
├── plan.md              # This file
├── research.md          # Phase 0 output
├── data-model.md        # Phase 1 output
├── quickstart.md        # Phase 1 output
├── contracts/           # Phase 1 output
│   ├── event-schema.md  # Structured event contract (integration spec)
│   └── api.md           # REST + WebSocket API contract
└── tasks.md             # Phase 2 output (/speckit.tasks)
```

### Source Code (repository root)

```text
execution/
├── monitor/                          # Python monitoring backend + shared client
│   ├── __init__.py
│   ├── client.py                     # MonitorClient — imported by all strategies
│   ├── events.py                     # Pydantic event schemas (the structured contract)
│   ├── models.py                     # Pydantic DB row models (Run, Task)
│   ├── db.py                         # SQLite setup, queries, migrations
│   ├── server.py                     # FastAPI app + uvicorn entry point
│   ├── progress.py                   # Timeline-based progress calculator
│   ├── router/
│   │   ├── __init__.py
│   │   ├── events.py                 # POST /api/events (event ingestion)
│   │   ├── runs.py                   # GET /api/runs, /api/runs/{run_id}
│   │   ├── tasks.py                  # GET /api/tasks, /api/tasks/{task_id}
│   │   └── ws.py                     # WS /ws (push updates to browser)
│   └── compat/
│       ├── __init__.py
│       └── log_adapter.py            # [HeartBeat] log line → structured event
│
├── monitor-ui/                       # Vite + React + TypeScript frontend
│   ├── src/
│   │   ├── main.tsx
│   │   ├── App.tsx
│   │   ├── components/
│   │   │   ├── RunTable.tsx          # Active runs overview table
│   │   │   ├── TaskRow.tsx           # Per-task row with heartbeat + progress
│   │   │   └── HeartbeatBadge.tsx    # Visual heartbeat health indicator
│   │   ├── pages/
│   │   │   ├── Dashboard.tsx         # /  — live runs + tasks
│   │   │   └── TaskDetail.tsx        # /tasks/:task_id — per-task event log
│   │   └── services/
│   │       ├── ws.ts                 # WebSocket connection manager
│   │       └── api.ts                # HTTP polling fallback
│   ├── index.html
│   ├── package.json
│   ├── tsconfig.json
│   └── vite.config.ts
│
├── twap_strategy.py                  # Modified: add MonitorClient integration
├── run_backtest.py                   # Modified: create run_id, pass env vars to workers
└── requirements-monitor.txt          # pip install list for monitor backend
```

**Structure Decision**: Web application (backend + frontend) with a shared Python client
library co-located in the repository root. Frontend build output will be served as static
files by FastAPI (`monitor-ui/dist/` → `/` route), so no separate web server is needed.
