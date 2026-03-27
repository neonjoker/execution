"""
OrderStateMachine — tracks per-child-order state transitions.

Contract 2: OrderStateMachine
  States: SUBMITTED, WORKING, CANCEL_REQUESTED, TERMINAL
  TERMINAL is idempotent: duplicate terminal callbacks silently ignored.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

logger = logging.getLogger(__name__)

_EPS = 1e-8


class ChildOrderState:
    SUBMITTED        = "SUBMITTED"
    WORKING          = "WORKING"
    CANCEL_REQUESTED = "CANCEL_REQUESTED"
    TERMINAL         = "TERMINAL"


@dataclass
class ChildOrderInfo:
    cl_id: str
    parent_order_id: str
    state: str
    requested_qty: int
    confirmed_working_qty: int
    cum_child_fill_qty: int
    submit_ts: datetime
    order_price: float
    terminal_reason: Optional[str] = None
    cancel_requested_flag: bool = False
    working_ts: Optional[datetime] = None
    cancel_request_ts: Optional[datetime] = None
    terminal_ts: Optional[datetime] = None

    @property
    def remaining_qty(self) -> int:
        return max(0, self.confirmed_working_qty - self.cum_child_fill_qty)


class OrderStateMachine:
    """
    Tracks state of all child orders across all parent orders.
    Shared instance — one per TwapStrategy.
    """

    def __init__(self) -> None:
        self._orders: dict[str, ChildOrderInfo] = {}  # cl_id → info

    def register(self, cl_id: str, parent_order_id: str, requested_qty: int,
                 submit_ts: datetime, order_price: float) -> None:
        """Register a new child order on placement."""
        self._orders[cl_id] = ChildOrderInfo(
            cl_id=cl_id,
            parent_order_id=parent_order_id,
            state=ChildOrderState.SUBMITTED,
            requested_qty=int(requested_qty),
            confirmed_working_qty=int(requested_qty),
            cum_child_fill_qty=0,
            submit_ts=submit_ts,
            order_price=float(order_price),
        )

    def transition_to_working(self, cl_id: str, ts: datetime) -> None:
        """SUBMITTED → WORKING."""
        info = self._orders.get(cl_id)
        if info is None or info.state == ChildOrderState.TERMINAL:
            return
        info.state = ChildOrderState.WORKING
        info.working_ts = ts

    def request_cancel(self, cl_id: str, ts: datetime) -> None:
        """WORKING → CANCEL_REQUESTED."""
        info = self._orders.get(cl_id)
        if info is None or info.state == ChildOrderState.TERMINAL:
            return
        info.state = ChildOrderState.CANCEL_REQUESTED
        info.cancel_requested_flag = True
        info.cancel_request_ts = ts

    def record_fill(self, cl_id: str, fill_qty: int, ts: datetime) -> bool:
        """Record a fill. Returns True if order reached TERMINAL state."""
        info = self._orders.get(cl_id)
        if info is None or info.state == ChildOrderState.TERMINAL:
            return False
        info.cum_child_fill_qty += int(fill_qty)
        if info.cum_child_fill_qty >= info.confirmed_working_qty:
            info.state = ChildOrderState.TERMINAL
            info.terminal_reason = 'filled'
            info.terminal_ts = ts
            return True
        return False

    def confirm_cancel(self, cl_id: str, cancelled_qty: int, ts: datetime) -> None:
        """CANCEL_REQUESTED → TERMINAL(cancelled)."""
        info = self._orders.get(cl_id)
        if info is None or info.state == ChildOrderState.TERMINAL:
            return
        info.state = ChildOrderState.TERMINAL
        info.terminal_reason = 'cancelled'
        info.terminal_ts = ts

    def confirm_reject(self, cl_id: str, ts: datetime) -> None:
        """Any non-terminal state → TERMINAL(rejected)."""
        info = self._orders.get(cl_id)
        if info is None or info.state == ChildOrderState.TERMINAL:
            return
        info.state = ChildOrderState.TERMINAL
        info.terminal_reason = 'rejected'
        info.terminal_ts = ts

    def get_state(self, cl_id: str) -> str:
        """Return current state string, or 'UNKNOWN' if not registered."""
        info = self._orders.get(cl_id)
        if info is None:
            return 'UNKNOWN'
        return info.state

    def get_order_info(self, cl_id: str) -> dict:
        """Return full order info dict for logging and feature computation."""
        info = self._orders.get(cl_id)
        if info is None:
            return {}
        return {
            'cl_id':                  info.cl_id,
            'parent_order_id':        info.parent_order_id,
            'state':                  info.state,
            'requested_qty':          info.requested_qty,
            'confirmed_working_qty':  info.confirmed_working_qty,
            'cum_child_fill_qty':     info.cum_child_fill_qty,
            'remaining_qty':          info.remaining_qty,
            'cancel_requested_flag':  info.cancel_requested_flag,
            'submit_ts':              info.submit_ts,
            'working_ts':             info.working_ts,
            'cancel_request_ts':      info.cancel_request_ts,
            'terminal_ts':            info.terminal_ts,
            'terminal_reason':        info.terminal_reason,
            'order_price':            info.order_price,
        }

    def get_active_orders(self, parent_order_id: str) -> list[dict]:
        """Return list of order info dicts in WORKING or CANCEL_REQUESTED state."""
        active_states = {ChildOrderState.WORKING, ChildOrderState.CANCEL_REQUESTED}
        return [
            self.get_order_info(cl_id)
            for cl_id, info in self._orders.items()
            if (info.parent_order_id == parent_order_id
                and info.state in active_states)
        ]

    def get_resting_order_features(self, parent_order_id: str,
                                    now: datetime, tick: dict) -> dict:
        """
        Compute resting-order feature dict (data-model.md §3e).
        Returns dict with all active_order_* fields.
        Returns {'active_order_exists': 0} if no active orders.
        """
        active = self.get_active_orders(parent_order_id)
        if not active:
            return {
                'active_order_exists':          0,
                'active_order_age_sec':         0.0,
                'active_order_price':           0.0,
                'active_order_qty':             0,
                'active_order_remaining_qty':   0,
                'active_partial_fill_ratio':    0.0,
                'active_order_price_offset_ticks': 0.0,
                'is_still_best':                0,
                'levels_behind_best':           0,
                'time_since_last_fill_sec':     0.0,
                'working_qty_ratio_to_parent':  0.0,
                'working_qty_ratio_to_depth1':  0.0,
            }

        # Use first WORKING order; fall back to CANCEL_REQUESTED
        order = next(
            (o for o in active if o['state'] == ChildOrderState.WORKING),
            active[0]
        )

        age_sec = (now - order['submit_ts']).total_seconds() if order.get('submit_ts') else 0.0

        bid_prices = tick.get('bid_price', []) if tick else []
        ask_prices = tick.get('ask_price', []) if tick else []
        bid1 = float(bid_prices[0]) / 10000.0 if bid_prices else 0.0
        ask1 = float(ask_prices[0]) / 10000.0 if ask_prices else 0.0
        ask1s = tick.get('ask_vol', [0])[0] if tick and tick.get('ask_vol') else 0
        _TICK = 0.01

        order_price = order.get('order_price', 0.0)
        remaining_qty = order.get('remaining_qty', 0)
        requested_qty = order.get('requested_qty', 0)
        cum_fill = order.get('cum_child_fill_qty', 0)

        # Price offset from bid1 (for buy orders; negative = passive)
        price_offset_ticks = 0.0
        if bid1 > 0 and _TICK > 0:
            price_offset_ticks = (order_price - bid1) / _TICK

        # is_still_best: 1 if price == bid1 (buy) or ask1 (sell)
        # We check against bid1 as a proxy (caller should adjust for side)
        is_still_best = 0
        levels_behind = 0
        if bid1 > 0:
            if abs(order_price - bid1) < _TICK / 2:
                is_still_best = 1
            else:
                diff = bid1 - order_price
                if diff > 0:
                    levels_behind = max(0, int(round(diff / _TICK)))

        partial_fill_ratio = cum_fill / max(requested_qty, 1)
        time_since_fill = age_sec  # no fill time tracking, use age

        return {
            'active_order_exists':             1,
            'active_order_age_sec':            float(age_sec),
            'active_order_price':              float(order_price),
            'active_order_qty':                int(requested_qty),
            'active_order_remaining_qty':      int(remaining_qty),
            'active_partial_fill_ratio':       float(partial_fill_ratio),
            'active_order_price_offset_ticks': float(price_offset_ticks),
            'is_still_best':                   int(is_still_best),
            'levels_behind_best':              int(levels_behind),
            'time_since_last_fill_sec':        float(time_since_fill),
            'working_qty_ratio_to_parent':     0.0,  # filled in by StateBuilder
            'working_qty_ratio_to_depth1':     float(remaining_qty / max(ask1s, 1)),
        }
