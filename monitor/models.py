"""Pydantic response models for REST + WebSocket output."""

from __future__ import annotations
from typing import Optional, Any, List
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


# ---------------------------------------------------------------------------
# Child-order analysis models (feature 002)
# ---------------------------------------------------------------------------

class ParentOrderSummary(BaseModel):
    parent_order_id: str
    symbol: str
    side: int
    total_qty: int
    start_time: str
    end_time: str
    run_id: str
    trade_date: str
    task_id: str


class ChildOrderRecord(BaseModel):
    cl_id: str
    parent_order_id: str
    symbol: str
    side: int
    volume: int
    price: float
    submit_time: str
    fill_status: str
    filled_volume: int
    filled_turnover: float
    is_ours: bool = True


class PriceTick(BaseModel):
    timestamp: str
    price: float
    bid_price: float
    ask_price: float
    volume: int


class ExecutionProgressPoint(BaseModel):
    timestamp: str
    cumulative_qty: int
    cumulative_pct: float
    is_ours: bool = True


class AnalysisResponse(BaseModel):
    parent_order: ParentOrderSummary
    price_series: List[PriceTick]
    our_orders: List[ChildOrderRecord]
    tca_orders: Optional[List[ChildOrderRecord]] = None
    our_progress: List[ExecutionProgressPoint]
    tca_progress: Optional[List[ExecutionProgressPoint]] = None
    has_tca_data: bool
    tca_unavailable_reason: Optional[str] = None
    fuzzy_match_tolerance_sec: int = 5


class ParentOrderListResponse(BaseModel):
    parent_orders: List[ParentOrderSummary]
    run_id: str
    run_status: str
    total_count: int
