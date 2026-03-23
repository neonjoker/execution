"""Pydantic response models for REST + WebSocket output."""

from __future__ import annotations
from typing import Optional, Any
from pydantic import BaseModel


class TaskResponse(BaseModel):
    task_id: str
    run_id: str
    pid: int
    trade_date: str
    worker_index: Optional[int]
    status: str
    last_heartbeat_at: Optional[str]
    progress_pct: float
    completed_orders: int
    total_orders: Optional[int]
    stats_snapshot: Optional[Any]
    started_at: str
    completed_at: Optional[str]
    error_message: Optional[str]
    recent_events: Optional[list["EventRecord"]] = None


class RunResponse(BaseModel):
    run_id: str
    template_name: str
    version: str
    codename: Optional[str]
    orders_tag: Optional[str]
    status: str
    created_at: str
    updated_at: str
    task_count: int = 0
    active_task_count: int = 0
    complete_task_count: int = 0
    tasks: Optional[list[TaskResponse]] = None


class EventRecord(BaseModel):
    id: int
    event_type: str
    received_at: str
    strategy_time: Optional[str]
    payload: Any


class DashboardUpdate(BaseModel):
    type: str   # snapshot | task_update | run_update | task_added | run_added
    data: Any
