"""
SafetyChecks — static safety filters applied before action scoring and order submission.

Contract 3: SafetyChecks
  filter_actions() — applies 6 filter rules in order
  clip_order_qty() — clips qty to available_to_send_qty, rounds to lot
  pre_submission_check() — final gate before td_order
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from execution.inventory_ledger import InventoryLedger
    from execution.order_state_machine import OrderStateMachine

logger = logging.getLogger(__name__)

# Actions that place new orders
_PLACE_ACTIONS = frozenset({
    'PLACE_PASSIVE_BEST', 'PLACE_PASSIVE_IMPROVE', 'PLACE_AGGRESSIVE_CROSS',
    'PASSIVE_BEST', 'PASSIVE_IMPROVE', 'AGGRESSIVE_CROSS', 'AGGRESSIVE_PLUS',
    'CANCEL_AND_REPRICE_PASSIVE', 'CANCEL_AND_CROSS',
})

# Actions that require an active resting order
_RESTING_REQUIRED = frozenset({
    'KEEP_EXISTING', 'CANCEL_EXISTING',
    'CANCEL_AND_REPRICE_PASSIVE', 'CANCEL_AND_CROSS',
})

# Actions that require NO active resting order (pure placement)
_NO_RESTING_REQUIRED = frozenset({
    'PLACE_PASSIVE_BEST', 'PLACE_PASSIVE_IMPROVE', 'PLACE_AGGRESSIVE_CROSS',
    'PASSIVE_BEST', 'PASSIVE_IMPROVE', 'AGGRESSIVE_CROSS', 'AGGRESSIVE_PLUS',
})


class SafetyChecks:
    """Static safety filter methods. No instance state."""

    @staticmethod
    def filter_actions(
        candidate_actions: list,
        ledger: 'InventoryLedger',
        state_machine: 'OrderStateMachine',
        parent_order_id: str,
        lot_size: int,
        risk_check_fail: bool = False,
        tail_window_flag: bool = False,
    ) -> tuple[list, dict]:
        """
        Filter candidate actions against safety constraints.

        Rules applied in order:
          1. risk_check_fail → block all except WAIT
          2. cancel_pending_qty > 0 → block all PLACE_* (cancel in flight)
          3. available_to_send_qty < lot_size → block all PLACE_*
          4. completion_rate >= 1.0 → block all PLACE_*
          5. No active resting order → block KEEP/CANCEL/CANCEL_AND_*
          6. Active resting order → block PLACE_PASSIVE_*, PLACE_AGGRESSIVE_*

        Returns:
            (legal_actions, blocked_reasons)
        """
        legal_actions = []
        blocked_reasons: dict[str, str] = {}

        active_orders = state_machine.get_active_orders(parent_order_id)
        has_resting = len(active_orders) > 0

        for action in candidate_actions:
            atype = action.action_type
            blocked = False
            reason = None

            # Rule 1: risk check fail
            if risk_check_fail and atype != 'WAIT':
                blocked = True
                reason = 'risk_check_fail'

            # Rule 2: cancel pending — block placement
            elif ledger.cancel_pending_qty > 0 and atype in _NO_RESTING_REQUIRED:
                blocked = True
                reason = f'cancel_pending_qty={ledger.cancel_pending_qty} > 0'

            # Rule 3: not enough available — block placement
            elif ledger.available_to_send_qty < lot_size and atype in _PLACE_ACTIONS:
                blocked = True
                reason = f'available_to_send_qty={ledger.available_to_send_qty} < lot_size={lot_size}'

            # Rule 4: completion rate >= 1.0 — block placement
            elif ledger.completion_rate >= 1.0 and atype in _PLACE_ACTIONS:
                blocked = True
                reason = f'completion_rate={ledger.completion_rate:.4f} >= 1.0'

            # Rule 5: no resting order — block resting-order actions
            elif not has_resting and atype in _RESTING_REQUIRED:
                blocked = True
                reason = 'no_active_resting_order'

            # Rule 6: resting order exists — block pure placement actions
            elif has_resting and atype in _NO_RESTING_REQUIRED:
                blocked = True
                reason = 'active_resting_order_exists'

            # Rule 7: tail window still requires available qty to be positive
            elif tail_window_flag and atype in _PLACE_ACTIONS and ledger.available_to_send_qty <= 0:
                blocked = True
                reason = 'tail_window_no_available_qty'

            if blocked:
                blocked_reasons[atype] = reason
            else:
                legal_actions.append(action)

        return legal_actions, blocked_reasons

    @staticmethod
    def clip_order_qty(raw_qty: int, ledger: 'InventoryLedger', lot_size: int) -> int:
        """
        Clip child order quantity to available_to_send_qty, then round down to lot.
        Returns 0 if result < lot_size.
        """
        clipped = min(int(raw_qty), ledger.available_to_send_qty)
        if lot_size > 0:
            clipped = (clipped // lot_size) * lot_size
        if clipped < lot_size:
            return 0
        return clipped

    @staticmethod
    def pre_submission_check(qty: int, ledger: 'InventoryLedger', lot_size: int) -> bool:
        """
        Final check immediately before td_order is called.
        Returns True if safe to submit, False if must revert to WAIT.
        """
        if qty <= 0:
            return False
        if qty > ledger.available_to_send_qty:
            return False
        if lot_size > 0 and qty < lot_size:
            return False
        if ledger.completion_rate >= 1.0:
            return False
        return True
