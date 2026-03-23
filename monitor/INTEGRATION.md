# MonitorClient Integration Guide

Add real-time monitoring to any strategy template in ~10 lines.

## Environment Variables

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `MONITOR_SERVER_URL` | No | _(unset)_ | Base URL, e.g. `http://localhost:8765`. When absent, `MonitorClient` is a **no-op** with zero overhead. |
| `MONITOR_RUN_ID` | No | auto-generated | Parent run ID. Set automatically by `run_backtest.py`. |
| `MONITOR_WORKER_INDEX` | No | _(unset)_ | 0-based index within a multi-worker run. Set by `run_backtest.py`. |

## Minimal Example (~10 lines)

```python
import os
from monitor.client import MonitorClient

class MyStrategy:
    def __init__(self, date_str, parent_orders):
        self._monitor = MonitorClient()
        self._monitor.task_started(
            pid=os.getpid(),
            trade_date=date_str,
            version='v1.0',
            template_name='my_strategy',
            total_orders=len(parent_orders),
        )

    def on_heartbeat(self, completed, total):
        self._monitor.heartbeat(completed_orders=completed, total_orders=total)

    def on_complete(self, completed, total):
        self._monitor.task_completed(completed_orders=completed, total_orders=total)

    def on_error(self, exc):
        self._monitor.task_failed(error=str(exc))
```

## Integration Checklist

1. Import `MonitorClient` from `monitor.client`
2. Instantiate in `__init__` (reads env vars automatically)
3. Call `task_started(...)` after loading parent orders
4. Call `heartbeat(...)` inside your heartbeat/timer loop
5. _(Optional)_ Call `progress(...)` at significant milestones
6. _(Optional)_ Call `stats(...)` to push arbitrary metrics
7. Call `task_completed(...)` in your shutdown/cleanup path
8. Call `task_failed(error=...)` in your top-level exception handler
9. **No dashboard code changes required**

## Event Schema Reference

See `specs/001-runtime-monitor-dashboard/contracts/event-schema.md` for the
full field-by-field specification and JSON examples.

## Notes

- `MonitorClient` uses a bounded in-process queue (max 256 items). If the
  monitor server is unreachable, events are silently dropped — strategy
  execution is never affected.
- All network I/O happens in a daemon background thread. `task_completed` and
  `task_failed` call a brief `queue.join()` (3 s max) to flush remaining events.
