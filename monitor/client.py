"""MonitorClient — fire-and-forget HTTP event emitter for strategy workers.

No-op when MONITOR_SERVER_URL is not set. All methods return immediately.
Events are enqueued and sent by a background daemon thread.

Heartbeat throttling: fast backtests emit heartbeats every 60 *simulation*
seconds, which can generate hundreds of events per real second. To prevent
queue flooding and dashboard lag, heartbeat() is throttled to at most one
enqueue per MONITOR_HB_REAL_INTERVAL real seconds (default 10 s).
"""

from __future__ import annotations
import logging
import os
import queue
import threading
import time
import uuid
from datetime import datetime
from typing import Optional
try:
    import urllib.request as _urllib
    import urllib.error as _urlerr
    import json as _json
except ImportError:
    pass

logger = logging.getLogger(__name__)

# Real-time interval between enqueued heartbeat events (seconds).
# Regardless of simulation speed, at most 1 heartbeat is sent per interval.
_DEFAULT_HB_REAL_INTERVAL = float(os.environ.get("MONITOR_HB_REAL_INTERVAL", "10"))


class MonitorClient:
    """
    Thread-safe, non-blocking client for the monitor server.

    Constructor reads from environment:
      MONITOR_SERVER_URL       — base URL, e.g. http://localhost:8765
      MONITOR_RUN_ID           — parent run id (set by run_backtest.py)
      MONITOR_WORKER_INDEX     — 0-based worker index within a multi-worker run
      MONITOR_HB_REAL_INTERVAL — real-time seconds between heartbeat sends (default 10)
    """

    def __init__(self) -> None:
        self._server_url: Optional[str] = os.environ.get("MONITOR_SERVER_URL", "").strip() or None
        if self._server_url is None:
            # No-op mode
            self._task_id: Optional[str] = None
            self._run_id:  Optional[str] = None
            return

        run_id = os.environ.get("MONITOR_RUN_ID", "").strip()
        if not run_id:
            run_id = f"run_{uuid.uuid4().hex[:8]}"
        self._run_id = run_id
        self._worker_index: Optional[int] = None
        _wi = os.environ.get("MONITOR_WORKER_INDEX", "").strip()
        if _wi.isdigit():
            self._worker_index = int(_wi)

        # task_id is set when task_started is called (needs pid + trade_date)
        self._task_id: Optional[str] = None

        # Real-time throttle for heartbeat events
        self._hb_real_interval: float = _DEFAULT_HB_REAL_INTERVAL
        self._last_hb_enqueue:  float = 0.0   # monotonic time of last enqueued heartbeat

        self._queue: queue.Queue = queue.Queue(maxsize=256)
        self._thread = threading.Thread(target=self._sender_loop, daemon=True)
        self._thread.start()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def task_started(self, pid: int, trade_date: str, version: str,
                     template_name: str, total_orders: Optional[int] = None,
                     **kwargs) -> None:
        if self._server_url is None:
            return
        self._task_id = f"task_{self._run_id}_{trade_date}_{pid}"
        self._enqueue({
            "event_type":    "task_started",
            "task_id":       self._task_id,
            "run_id":        self._run_id,
            "timestamp":     self._ts(),
            "pid":           pid,
            "trade_date":    trade_date,
            "version":       version,
            "template_name": template_name,
            "worker_index":  self._worker_index,
            "total_orders":  total_orders,
            **{k: v for k, v in kwargs.items() if k in ("codename", "orders_tag")},
        })

    def heartbeat(self, completed_orders: int, total_orders: int,
                  progress_pct: Optional[float] = None,
                  strategy_time: Optional[str] = None,
                  **kwargs) -> None:
        """
        Enqueue a heartbeat event, subject to real-time throttle.

        Fast backtests fire heartbeats every 60 simulation seconds (hundreds per
        real second). This method drops heartbeats that arrive less than
        MONITOR_HB_REAL_INTERVAL real seconds after the previous enqueued one,
        keeping the network/queue load constant regardless of simulation speed.

        strategy_time: ISO-8601 string of the strategy's *simulation* clock
            (e.g. "2025-12-19T10:30:00.000000"). Used by the server to compute
            timeline-based progress. If omitted, wall-clock time is used, which
            will give wrong progress percentages for backtests run outside
            trading hours.
        """
        if self._server_url is None or self._task_id is None:
            return
        now_real = time.monotonic()
        if now_real - self._last_hb_enqueue < self._hb_real_interval:
            return  # throttled — skip this heartbeat
        self._last_hb_enqueue = now_real

        payload: dict = {
            "event_type":       "heartbeat",
            "task_id":          self._task_id,
            "run_id":           self._run_id,
            "timestamp":        strategy_time if strategy_time is not None else self._ts(),
            "completed_orders": completed_orders,
            "total_orders":     total_orders,
            "progress_pct":     progress_pct,
        }
        for k in ("pending_child_orders", "total_filled_volume",
                  "total_volume", "trade_count"):
            if k in kwargs:
                payload[k] = kwargs[k]
        self._enqueue(payload)

    def progress(self, completed_orders: int, total_orders: int,
                 progress_pct: float) -> None:
        if self._server_url is None or self._task_id is None:
            return
        self._enqueue({
            "event_type":       "progress",
            "task_id":          self._task_id,
            "run_id":           self._run_id,
            "timestamp":        self._ts(),
            "completed_orders": completed_orders,
            "total_orders":     total_orders,
            "progress_pct":     progress_pct,
        })

    def stats(self, stats_dict: dict) -> None:
        if self._server_url is None or self._task_id is None:
            return
        self._enqueue({
            "event_type": "stats",
            "task_id":    self._task_id,
            "run_id":     self._run_id,
            "timestamp":  self._ts(),
            "stats":      stats_dict,
        })

    def task_completed(self, completed_orders: int = 0, total_orders: int = 0,
                       **kwargs) -> None:
        if self._server_url is None or self._task_id is None:
            return
        payload = {
            "event_type":       "task_completed",
            "task_id":          self._task_id,
            "run_id":           self._run_id,
            "timestamp":        self._ts(),
            "completed_orders": completed_orders,
            "total_orders":     total_orders,
        }
        if "final_stats" in kwargs:
            payload["final_stats"] = kwargs["final_stats"]
        # Drain any queued heartbeats so the terminal event is sent quickly
        self._drain_heartbeats()
        self._enqueue(payload)
        self._flush(timeout=8.0)

    def task_failed(self, error: str, completed_orders: Optional[int] = None,
                    total_orders: Optional[int] = None, **kwargs) -> None:
        if self._server_url is None or self._task_id is None:
            return
        self._drain_heartbeats()
        self._enqueue({
            "event_type":       "task_failed",
            "task_id":          self._task_id,
            "run_id":           self._run_id,
            "timestamp":        self._ts(),
            "error":            error,
            "completed_orders": completed_orders,
            "total_orders":     total_orders,
        })
        self._flush(timeout=8.0)

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    @staticmethod
    def _ts() -> str:
        return datetime.now().strftime("%Y-%m-%dT%H:%M:%S.%f")

    def _enqueue(self, payload: dict) -> None:
        try:
            self._queue.put_nowait(payload)
        except queue.Full:
            logger.debug("MonitorClient queue full, dropping event")

    def _drain_heartbeats(self) -> None:
        """
        Remove queued heartbeat events so the terminal event (completed/failed)
        can be enqueued and sent promptly without waiting for a backlog.
        """
        drained = 0
        while True:
            try:
                item = self._queue.get_nowait()
                if item.get("event_type") == "heartbeat":
                    # Discard stale heartbeat, mark done so queue.join() stays valid
                    self._queue.task_done()
                    drained += 1
                else:
                    # Non-heartbeat item — put it back (best-effort)
                    try:
                        self._queue.put_nowait(item)
                    except queue.Full:
                        self._queue.task_done()
                    break
            except queue.Empty:
                break
        if drained:
            logger.debug("MonitorClient drained %d queued heartbeats", drained)

    def _flush(self, timeout: float = 8.0) -> None:
        """
        Wait up to `timeout` real seconds for the sender thread to drain the
        queue. Uses threading.Event so it never blocks indefinitely.

        queue.Queue.join() has no timeout parameter — this is the correct fix.
        """
        done = threading.Event()

        def _wait() -> None:
            self._queue.join()
            done.set()

        t = threading.Thread(target=_wait, daemon=True)
        t.start()
        done.wait(timeout=timeout)
        # If timeout fires, we continue anyway — the daemon thread keeps running
        # and will finish sending in the background before the process exits.

    def _sender_loop(self) -> None:
        url = f"{self._server_url}/api/events"
        while True:
            try:
                payload = self._queue.get(timeout=1.0)
                try:
                    data = _json.dumps(payload).encode()
                    req = _urllib.Request(
                        url, data=data,
                        headers={"Content-Type": "application/json"},
                        method="POST",
                    )
                    with _urllib.urlopen(req, timeout=5) as resp:
                        resp.read()
                except Exception as exc:
                    logger.debug("MonitorClient send failed: %s", exc)
                finally:
                    self._queue.task_done()
            except queue.Empty:
                continue
            except Exception as exc:
                logger.debug("MonitorClient sender error: %s", exc)
