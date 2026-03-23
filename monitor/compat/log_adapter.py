"""Log compatibility adapter — parses [HeartBeat] log lines from twap_strategy.py.

This is a secondary, degraded path. It cannot derive task_id or run_id from
log lines alone, so it cannot integrate with the structured event pipeline
without additional context supplied by the caller.
"""

from __future__ import annotations
import re
from typing import Optional

# Matches: [HeartBeat] HH:MM:SS completed=N/M pending=P filled=F/T trades=C
_PATTERN = re.compile(
    r"\[HeartBeat\]\s+"
    r"(?P<time>\d{2}:\d{2}:\d{2})\s+"
    r"completed=(?P<completed>\d+)/(?P<total>\d+)\s+"
    r"pending=(?P<pending>\d+)\s+"
    r"filled=(?P<filled>\d+)/(?P<total_vol>\d+)\s+"
    r"trades=(?P<trades>\d+)"
)


def parse_heartbeat_line(line: str) -> Optional[dict]:
    """
    Parse a [HeartBeat] log line into a partial HeartbeatEvent-compatible dict.

    Returns None for non-matching lines.

    NOTE: `task_id` and `run_id` cannot be derived from log lines alone.
    The caller must supply these fields before the dict can be used as a
    structured event.

    Example input:
        [HeartBeat] 10:30:00 completed=412/1850 pending=8 filled=2480000/11100000 trades=6450

    Returns:
        {
            "event_type": "heartbeat",
            "timestamp": "10:30:00",        # HH:MM:SS only — caller must prefix date
            "completed_orders": 412,
            "total_orders": 1850,
            "pending_child_orders": 8,
            "total_filled_volume": 2480000,
            "total_volume": 11100000,
            "trade_count": 6450,
            # task_id and run_id NOT present — caller must add
        }
    """
    m = _PATTERN.search(line)
    if m is None:
        return None
    return {
        "event_type":           "heartbeat",
        "timestamp":            m.group("time"),
        "completed_orders":     int(m.group("completed")),
        "total_orders":         int(m.group("total")),
        "pending_child_orders": int(m.group("pending")),
        "total_filled_volume":  int(m.group("filled")),
        "total_volume":         int(m.group("total_vol")),
        "trade_count":          int(m.group("trades")),
    }
