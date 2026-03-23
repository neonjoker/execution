# Structured Event Contract

**Version**: 1.0
**Status**: Canonical — this is the normative integration reference for all strategy templates.
**Date**: 2026-03-23

---

## Overview

Any strategy template in this repository MUST emit the events defined here to integrate
with the monitoring dashboard. Emit events through `monitor.client.MonitorClient`.
Log-based compatibility (parsing `[HeartBeat]` lines) is a secondary fallback only and
does not provide full functionality.

---

## Environment Variables (Strategy Side)

| Variable | Required | Description |
|----------|----------|-------------|
| `MONITOR_SERVER_URL` | No | Base URL of the monitor server. Default: not set → MonitorClient is a no-op. Example: `http://localhost:8765` |
| `MONITOR_RUN_ID` | No | Parent run identifier (set by `run_backtest.py`). If absent, MonitorClient generates a standalone run ID. |

When both are absent the strategy runs normally with no monitoring overhead.

---

## Common Fields (all events)

Every event MUST include these fields:

| Field | Type | Description |
|-------|------|-------------|
| `event_type` | `string` | One of the event type identifiers below. |
| `task_id` | `string` | Unique task identifier. Format: `task_{run_id}_{trade_date}_{pid}`. |
| `run_id` | `string` | Parent run identifier. |
| `timestamp` | `string` | ISO-8601 datetime from the strategy's internal clock. Format: `YYYY-MM-DDTHH:MM:SS.ffffff` |

---

## Event: `task_started`

**When to emit**: At the beginning of strategy initialization, after parent orders are loaded.

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `event_type` | `"task_started"` | ✅ | |
| `task_id` | `string` | ✅ | |
| `run_id` | `string` | ✅ | |
| `timestamp` | `string` | ✅ | |
| `pid` | `integer` | ✅ | `os.getpid()` |
| `trade_date` | `string` | ✅ | YYYYMMDD format |
| `version` | `string` | ✅ | Strategy version from config, e.g., `v1.0` |
| `template_name` | `string` | ✅ | Strategy script name, e.g., `twap_strategy` |
| `codename` | `string \| null` | — | Human-readable version alias, e.g., `Falcon` |
| `orders_tag` | `string \| null` | — | Subset tag, e.g., `overfill`. Null if default. |
| `worker_index` | `integer \| null` | — | 0-based position in multi-worker run. Null for single-process. |
| `total_orders` | `integer \| null` | — | Total parent orders for this date. Null if unknown at start. |

**Example**:
```json
{
  "event_type": "task_started",
  "task_id": "task_run_a1b2c3d4_20251219_12345",
  "run_id": "run_a1b2c3d4",
  "timestamp": "2025-12-19T09:29:58.123456",
  "pid": 12345,
  "trade_date": "20251219",
  "version": "v1.0",
  "template_name": "twap_strategy",
  "codename": null,
  "orders_tag": null,
  "worker_index": 2,
  "total_orders": 1850
}
```

---

## Event: `heartbeat`

**When to emit**: On every heartbeat interval (default: 60 seconds, matching `heartbeat_interval_sec`).

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `event_type` | `"heartbeat"` | ✅ | |
| `task_id` | `string` | ✅ | |
| `run_id` | `string` | ✅ | |
| `timestamp` | `string` | ✅ | Strategy internal time |
| `completed_orders` | `integer` | ✅ | Count of fully completed parent orders |
| `total_orders` | `integer` | ✅ | Total parent orders for this date |
| `progress_pct` | `float \| null` | — | 0.0–100.0. If provided, overrides timeline-derived progress. |
| `pending_child_orders` | `integer \| null` | — | Active child orders in flight |
| `total_filled_volume` | `integer \| null` | — | Cumulative filled shares |
| `total_volume` | `integer \| null` | — | Total shares across all parent orders |
| `trade_count` | `integer \| null` | — | Total executed trades |

**Example**:
```json
{
  "event_type": "heartbeat",
  "task_id": "task_run_a1b2c3d4_20251219_12345",
  "run_id": "run_a1b2c3d4",
  "timestamp": "2025-12-19T10:30:00.000000",
  "completed_orders": 412,
  "total_orders": 1850,
  "progress_pct": null,
  "pending_child_orders": 8,
  "total_filled_volume": 2480000,
  "total_volume": 11100000,
  "trade_count": 6450
}
```

---

## Event: `progress`

**When to emit**: Optional. Emit when a significant execution milestone occurs (e.g., every
N order completions). Provides more granular updates than heartbeat alone.

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `event_type` | `"progress"` | ✅ | |
| `task_id` | `string` | ✅ | |
| `run_id` | `string` | ✅ | |
| `timestamp` | `string` | ✅ | |
| `completed_orders` | `integer` | ✅ | |
| `total_orders` | `integer` | ✅ | |
| `progress_pct` | `float` | ✅ | Explicit progress percentage 0.0–100.0 |

---

## Event: `stats`

**When to emit**: Optional. Emit arbitrary strategy-specific statistics for display in
the task detail view. Does not update completion counts.

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `event_type` | `"stats"` | ✅ | |
| `task_id` | `string` | ✅ | |
| `run_id` | `string` | ✅ | |
| `timestamp` | `string` | ✅ | |
| `stats` | `object` | ✅ | Arbitrary key-value pairs. String keys, JSON-serializable values. |

**Example**:
```json
{
  "event_type": "stats",
  "task_id": "task_run_a1b2c3d4_20251219_12345",
  "run_id": "run_a1b2c3d4",
  "timestamp": "2025-12-19T11:00:00.000000",
  "stats": {
    "cancel_count": 245,
    "tail_phase_entries": 12,
    "avg_slot_fill_pct": 94.2
  }
}
```

---

## Event: `task_completed`

**When to emit**: When the strategy finishes processing all parent orders or the
trading session ends normally.

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `event_type` | `"task_completed"` | ✅ | |
| `task_id` | `string` | ✅ | |
| `run_id` | `string` | ✅ | |
| `timestamp` | `string` | ✅ | |
| `completed_orders` | `integer` | ✅ | Final completed parent order count |
| `total_orders` | `integer` | ✅ | Total parent orders |
| `final_stats` | `object \| null` | — | Final summary stats dict |

---

## Event: `task_failed`

**When to emit**: When the strategy exits due to an unrecoverable error.

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `event_type` | `"task_failed"` | ✅ | |
| `task_id` | `string` | ✅ | |
| `run_id` | `string` | ✅ | |
| `timestamp` | `string` | ✅ | |
| `error` | `string` | ✅ | Error message or exception string |
| `completed_orders` | `integer \| null` | — | Orders completed before failure |
| `total_orders` | `integer \| null` | — | Total orders (if known) |

---

## Compatibility Adapter (Log-Based Fallback)

If a strategy cannot be modified to emit structured events, the monitor server can
optionally parse its stdout/stderr using the log compatibility adapter. This is a
**secondary, degraded path** only.

Recognized log line pattern (existing `twap_strategy.py` format):
```
[HeartBeat] HH:MM:SS completed=N/M pending=P filled=F/T trades=C
```

Fields extracted: `completed_orders` (N), `total_orders` (M), `pending_child_orders` (P),
`total_filled_volume` (F), `total_volume` (T), `trade_count` (C).

**Limitations of compatibility path**:
- Cannot determine `run_id` or `task_id` without structured identity
- Cannot detect `task_started` / `task_completed` / `task_failed` events
- `progress_pct` must be timeline-derived (no explicit value available)
- Requires the monitor server to have access to the subprocess stdout stream

---

## Integration Checklist for Strategy Authors

To integrate a new strategy with the monitoring dashboard:

1. Import `MonitorClient` from `monitor.client`
2. Construct `MonitorClient(run_id, task_id, server_url)` using env vars in `__init__`
3. Call `client.task_started(...)` after loading parent orders
4. Call `client.heartbeat(...)` inside your heartbeat/timer loop
5. Optionally call `client.progress(...)` and `client.stats(...)` for richer data
6. Call `client.task_completed(...)` in your shutdown/cleanup path
7. Call `client.task_failed(error=...)` in your top-level exception handler
8. No dashboard code changes are required

The `MonitorClient` is a no-op when `MONITOR_SERVER_URL` is not set — existing runs
without a monitor server are unaffected.
