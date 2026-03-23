# Quickstart: Runtime Monitoring Dashboard

**Feature**: 001-runtime-monitor-dashboard
**Date**: 2026-03-23

---

## Prerequisites

- Python venv active: `D:/GTHT/optimal_execution/.venv/Scripts/activate`
- Node.js 20+ installed (for frontend build only)
- Monitor backend dependencies installed (one-time):

```bash
pip install fastapi "uvicorn[standard]" pydantic aiosqlite
```

---

## Step 1 — Build the Frontend (one-time, after code changes)

```bash
cd D:/GTHT/execution/monitor-ui
npm install
npm run build
# Output: monitor-ui/dist/
```

---

## Step 2 — Start the Monitor Server

```bash
cd D:/GTHT/execution
python -m monitor.server
# Server starts at http://localhost:8765
# Dashboard UI: http://localhost:8765
# API base:     http://localhost:8765/api/
# WebSocket:    ws://localhost:8765/ws
```

Optional environment variables:
```bash
MONITOR_PORT=8765          # Server port (default: 8765)
MONITOR_DB_PATH=monitor/monitor.db  # SQLite DB path (default: monitor/monitor.db)
MONITOR_HEARTBEAT_TIMEOUT=30        # Seconds before task marked stale (default: 30)
```

---

## Step 3a — Single-Date Run with Monitoring

```bash
# In a second terminal (venv active):
set MONITOR_SERVER_URL=http://localhost:8765
python twap_strategy.py --date 20251219
```

Open `http://localhost:8765` — the strategy run appears within 5 seconds.

---

## Step 3b — Multi-Worker Run with Monitoring

```bash
# In a second terminal (venv active):
set MONITOR_SERVER_URL=http://localhost:8765
python run_backtest.py --workers 4 --dates 20251215,20251216,20251217,20251218,20251219
```

The dashboard shows one parent run with all 5 worker tasks, each with its own
heartbeat indicator and progress bar.

---

## Step 4 — Verify

Dashboard should show:
- ✅ Each worker as a separate row with correct date, version, and orders tag
- ✅ Heartbeat indicator green for active workers
- ✅ Progress percentage updating every ~60 seconds (heartbeat interval)
- ✅ Completed / total parent orders per task
- ✅ Task transitions to `complete` when the worker exits normally

---

## Running Without the Monitor Server

Strategies run normally when `MONITOR_SERVER_URL` is not set. The `MonitorClient`
becomes a no-op with zero overhead. No changes to existing backtest workflow.

---

## Integrating a New Strategy Template

1. Import `MonitorClient` from `monitor.client`
2. In `__init__`: construct client from env vars
3. Emit required events at the points described in `contracts/event-schema.md`
4. No dashboard code changes needed

See `contracts/event-schema.md` for the full integration checklist.

---

## Frontend Development Mode

```bash
cd D:/GTHT/execution/monitor-ui
npm run dev
# Dev server at http://localhost:5173 (proxies /api/ and /ws to localhost:8765)
```

---

## Troubleshooting

| Symptom | Check |
|---------|-------|
| Strategy not appearing in dashboard | Verify `MONITOR_SERVER_URL` is set in the strategy's terminal |
| Task shows stale immediately | Check server is reachable: `curl http://localhost:8765/health` |
| Dashboard blank | Confirm `npm run build` ran and `monitor-ui/dist/` exists |
| WebSocket not connecting | Check browser console for ws:// errors; ensure port 8765 is free |
