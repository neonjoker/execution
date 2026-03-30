"""
WorkingOrderBuilder — extracts resting-order feature dict from OrderStateMachine.

Thin wrapper that handles the missing-tick / no-active-order case.
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from execution.order_state_machine import OrderStateMachine


class WorkingOrderBuilder:
    """
    Stateless helper for resting-order feature extraction.
    Wraps OrderStateMachine.get_resting_order_features() with safe fallback.
    """

    @staticmethod
    def build(parent_order_id: str,
              state_machine: 'OrderStateMachine',
              now: datetime,
              tick: dict,
              target_qty: int = 0,
              side: int = 1) -> dict:
        """
        Returns resting-order feature dict (data-model.md §3e).
        If no active order or state_machine is None, returns zero-filled dict.
        """
        if state_machine is None:
            return {'active_order_exists': 0}
        feats = state_machine.get_resting_order_features(parent_order_id, now, tick, side=side)
        remaining_qty = float(feats.get('active_order_remaining_qty', 0.0))
        if target_qty > 0:
            feats['working_qty_ratio_to_parent'] = remaining_qty / target_qty
        feats.setdefault('active_order_stale_score', 0.0)
        feats.setdefault('active_order_lost_priority_score', 0.0)
        return feats
