"""Pydantic event schemas — the structured contract for all MonitorClient events."""

from __future__ import annotations
from enum import Enum
from typing import Optional, Union
from pydantic import BaseModel


class EventType(str, Enum):
    task_started = "task_started"
    heartbeat = "heartbeat"
    progress = "progress"
    stats = "stats"
    task_completed = "task_completed"
    task_failed = "task_failed"


# ---------------------------------------------------------------------------
# Common base
# ---------------------------------------------------------------------------

class BaseEvent(BaseModel):
    event_type: EventType
    task_id: str
    run_id: str
    timestamp: str  # ISO-8601 from strategy clock


# ---------------------------------------------------------------------------
# Individual event types
# ---------------------------------------------------------------------------

class TaskStartedEvent(BaseEvent):
    event_type: EventType = EventType.task_started
    pid: int
    trade_date: str               # YYYYMMDD
    version: str
    template_name: str
    codename: Optional[str] = None
    orders_tag: Optional[str] = None
    worker_index: Optional[int] = None
    total_orders: Optional[int] = None


class HeartbeatEvent(BaseEvent):
    event_type: EventType = EventType.heartbeat
    completed_orders: int
    total_orders: int
    progress_pct: Optional[float] = None
    pending_child_orders: Optional[int] = None
    total_filled_volume: Optional[int] = None
    total_volume: Optional[int] = None
    trade_count: Optional[int] = None


class ProgressEvent(BaseEvent):
    event_type: EventType = EventType.progress
    completed_orders: int
    total_orders: int
    progress_pct: float


class StatsEvent(BaseEvent):
    event_type: EventType = EventType.stats
    stats: dict


class TaskCompletedEvent(BaseEvent):
    event_type: EventType = EventType.task_completed
    completed_orders: int
    total_orders: int
    final_stats: Optional[dict] = None


class TaskFailedEvent(BaseEvent):
    event_type: EventType = EventType.task_failed
    error: str
    completed_orders: Optional[int] = None
    total_orders: Optional[int] = None


# ---------------------------------------------------------------------------
# Discriminated union for parsing inbound events
# ---------------------------------------------------------------------------

AnyEvent = Union[
    TaskStartedEvent,
    HeartbeatEvent,
    ProgressEvent,
    StatsEvent,
    TaskCompletedEvent,
    TaskFailedEvent,
]


def parse_event(data: dict) -> AnyEvent:
    """Parse a raw dict into the appropriate event type."""
    et = data.get("event_type")
    mapping = {
        EventType.task_started: TaskStartedEvent,
        EventType.heartbeat: HeartbeatEvent,
        EventType.progress: ProgressEvent,
        EventType.stats: StatsEvent,
        EventType.task_completed: TaskCompletedEvent,
        EventType.task_failed: TaskFailedEvent,
    }
    cls = mapping.get(et)
    if cls is None:
        raise ValueError(f"Unknown event_type: {et!r}")
    return cls(**data)
