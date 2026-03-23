# API Contract: Monitor Server

**Version**: 1.0
**Base URL**: `http://localhost:8765` (configurable via `MONITOR_SERVER_URL`)
**Date**: 2026-03-23

---

## REST Endpoints

### POST /api/events

Ingest a structured event from a strategy worker. Used by `MonitorClient`.

**Request body**: JSON object matching one of the event types in `event-schema.md`.

**Response**:
- `202 Accepted` — event accepted and queued for processing
- `422 Unprocessable Entity` — malformed event (schema validation failure); event dropped

**Notes**:
- The server MUST respond immediately; processing is async.
- Malformed events are logged and dropped; they MUST NOT cause 5xx errors.

---

### GET /api/runs

List all runs in the current session.

**Response** `200 OK`:
```json
{
  "runs": [
    {
      "run_id": "run_a1b2c3d4",
      "template_name": "twap_strategy",
      "version": "v1.0",
      "codename": null,
      "orders_tag": null,
      "status": "active",
      "created_at": "2025-12-19T09:29:58.000000",
      "updated_at": "2025-12-19T10:30:00.000000",
      "task_count": 4,
      "active_task_count": 3,
      "complete_task_count": 1
    }
  ]
}
```

---

### GET /api/runs/{run_id}

Run detail with all tasks.

**Response** `200 OK`:
```json
{
  "run_id": "run_a1b2c3d4",
  "template_name": "twap_strategy",
  "version": "v1.0",
  "codename": null,
  "orders_tag": null,
  "status": "active",
  "created_at": "...",
  "updated_at": "...",
  "tasks": [ /* array of TaskResponse objects */ ]
}
```

**Response** `404 Not Found` — run_id not found in current session.

---

### GET /api/tasks

List all tasks in the current session.

**Query params**:
- `run_id` (optional): filter by run
- `status` (optional): filter by status (`active`, `complete`, `stale`, `error`)

**Response** `200 OK`:
```json
{
  "tasks": [
    {
      "task_id": "task_run_a1b2c3d4_20251219_12345",
      "run_id": "run_a1b2c3d4",
      "pid": 12345,
      "trade_date": "20251219",
      "worker_index": 2,
      "status": "active",
      "last_heartbeat_at": "2025-12-19T10:30:00.000000",
      "progress_pct": 44.3,
      "completed_orders": 412,
      "total_orders": 1850,
      "stats_snapshot": { "cancel_count": 245 },
      "started_at": "2025-12-19T09:29:58.000000",
      "completed_at": null,
      "error_message": null
    }
  ]
}
```

---

### GET /api/tasks/{task_id}

Task detail with recent events.

**Response** `200 OK`: Single `TaskResponse` object (same shape as above) plus:
```json
{
  ...,
  "recent_events": [
    {
      "id": 42,
      "event_type": "heartbeat",
      "received_at": "2025-12-19T10:30:00.123456",
      "strategy_time": "2025-12-19T10:30:00.000000",
      "payload": { ... }
    }
  ]
}
```
`recent_events` returns the 50 most recent events for this task, newest first.

**Response** `404 Not Found`.

---

### GET /api/tasks/{task_id}/events

Full event log for a task.

**Query params**:
- `limit` (optional, default 100, max 1000)
- `offset` (optional, default 0)
- `event_type` (optional): filter by event type

**Response** `200 OK`:
```json
{
  "task_id": "...",
  "total": 284,
  "events": [ /* array of EventRecord */ ]
}
```

---

## WebSocket: /ws

**Protocol**: Standard WebSocket.

### Connection

Connect to `ws://localhost:8765/ws`. On successful connection the server immediately
sends the current full state snapshot:

```json
{
  "type": "snapshot",
  "data": {
    "runs": [ /* all RunResponse objects */ ],
    "tasks": [ /* all TaskResponse objects */ ]
  }
}
```

### Push Updates

After the initial snapshot, the server pushes delta updates when state changes:

**Task update**:
```json
{
  "type": "task_update",
  "data": { /* single TaskResponse object */ }
}
```

**Run update**:
```json
{
  "type": "run_update",
  "data": { /* single RunResponse object */ }
}
```

**New task registered**:
```json
{
  "type": "task_added",
  "data": { /* single TaskResponse object */ }
}
```

**New run registered**:
```json
{
  "type": "run_added",
  "data": { /* single RunResponse object */ }
}
```

### HTTP Polling Fallback

For environments where WebSocket is unavailable, the dashboard can poll
`GET /api/runs` and `GET /api/tasks` every 5 seconds. This is the
HTTP polling fallback described in FR-005.

---

## Static Files

`GET /` and all non-API routes serve the built Vite+React frontend from
`monitor-ui/dist/`. This allows the dashboard to be accessed at
`http://localhost:8765` in a browser.

---

## Health Check

`GET /health` — returns `{"status": "ok"}` with `200 OK`. Used to verify the
server is running before strategy workers attempt to connect.
