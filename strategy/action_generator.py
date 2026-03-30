"""
Action dataclass and ActionGenerator for Adaptive TWAP v1.2 (Ledger).

Defines action types and generates candidate actions from a state dict.
v1.2 adds: WAIT, PLACE_*, KEEP_EXISTING, CANCEL_EXISTING, CANCEL_AND_REPRICE_* types
           and generate_unified() for the full resting-order aware action space.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, TYPE_CHECKING

if TYPE_CHECKING:
    from execution.inventory_ledger import InventoryLedger
    from execution.order_state_machine import OrderStateMachine


# ---------------------------------------------------------------------------
# ActionType constants
# ---------------------------------------------------------------------------

class ActionType:
    # v1.1 backward-compat aliases (retained)
    PASSIVE_BEST      = "PASSIVE_BEST"
    PASSIVE_IMPROVE   = "PASSIVE_IMPROVE"
    AGGRESSIVE_CROSS  = "AGGRESSIVE_CROSS"
    AGGRESSIVE_PLUS   = "AGGRESSIVE_PLUS"

    # v1.2 canonical placement actions (no resting order)
    WAIT                    = "WAIT"
    PLACE_PASSIVE_BEST      = "PLACE_PASSIVE_BEST"
    PLACE_PASSIVE_IMPROVE   = "PLACE_PASSIVE_IMPROVE"
    PLACE_AGGRESSIVE_CROSS  = "PLACE_AGGRESSIVE_CROSS"

    # v1.2 resting-order management actions
    KEEP_EXISTING           = "KEEP_EXISTING"
    CANCEL_EXISTING         = "CANCEL_EXISTING"
    CANCEL_AND_REPRICE_PASSIVE = "CANCEL_AND_REPRICE_PASSIVE"
    CANCEL_AND_CROSS        = "CANCEL_AND_CROSS"

    # Combined list of all v1.2 types
    ALL = [
        WAIT,
        PLACE_PASSIVE_BEST, PLACE_PASSIVE_IMPROVE, PLACE_AGGRESSIVE_CROSS,
        KEEP_EXISTING, CANCEL_EXISTING, CANCEL_AND_REPRICE_PASSIVE, CANCEL_AND_CROSS,
        # v1.1 aliases
        PASSIVE_BEST, PASSIVE_IMPROVE, AGGRESSIVE_CROSS, AGGRESSIVE_PLUS,
    ]


# ---------------------------------------------------------------------------
# Action dataclass
# ---------------------------------------------------------------------------

@dataclass
class Action:
    action_type: str            # One of ActionType constants
    order_price: float          # Limit price (yuan); 0.0 for WAIT/KEEP/CANCEL
    order_qty: int              # Shares, rounded to lot; 0 for WAIT/KEEP/CANCEL
    price_minus_bid1_ticks: float
    price_minus_ask1_ticks: float
    wait_horizon_sec: int = 5
    cancel_target_cl_id: Optional[str] = None  # cl_id of child order to cancel; None for non-cancel


# ---------------------------------------------------------------------------
# ActionGenerator
# ---------------------------------------------------------------------------

_TICK_SIZE = 0.01   # 1 tick = 0.01 yuan = 100 raw units


class ActionGenerator:
    """
    Generates up to 4 candidate Action objects from a state dict.

    Contract 2: generate(state, po, shortfall, config) -> list[Action]
    Returns [] if shortfall == 0 or state is None.
    child_qty is the same across all actions.
    """

    def generate(self, state: dict, po, shortfall: int, config: dict) -> list[Action]:
        """
        state    : output of StateBuilder.build() (natural units)
        po       : ParentOrder
        shortfall: remaining volume budget (already rounded to lot)
        config   : adaptive config sub-dict from strategy.yaml
        """
        if state is None or shortfall <= 0:
            return []

        lot = po.lot_size()
        if lot <= 0:
            return []

        bid1 = state.get('bid1_price', 0.0)
        ask1 = state.get('ask1_price', 0.0)
        opp_depth1 = state.get('opp_depth_1', 0)
        trade_volume_10s = state.get('trade_volume_10s', 0)

        if bid1 <= 0 or ask1 <= 0:
            return []

        # Liquidity budget
        k_depth = float(config.get('k_depth', 0.5))
        k_flow  = float(config.get('k_flow',  0.15))
        liquidity_budget = int(k_depth * opp_depth1 + k_flow * trade_volume_10s)

        # Cap child quantity
        max_child = int(config.get('max_child_vol', shortfall))
        child_qty = min(shortfall, max_child, max(liquidity_budget, lot))
        child_qty = (child_qty // lot) * lot

        if child_qty < lot:
            return []

        side = po.side  # 1=buy, -1=sell

        actions = []
        for atype in ActionType.ALL:
            price = self._compute_price(atype, bid1, ask1, side)
            pmb   = (price - bid1) / _TICK_SIZE
            pma   = (price - ask1) / _TICK_SIZE
            actions.append(Action(
                action_type=atype,
                order_price=round(price, 4),
                order_qty=child_qty,
                price_minus_bid1_ticks=round(pmb, 4),
                price_minus_ask1_ticks=round(pma, 4),
                wait_horizon_sec=5,
            ))

        return actions

    def generate_unified(
        self,
        state: dict,
        po,
        ledger: 'InventoryLedger',
        state_machine: 'OrderStateMachine',
        config: dict,
    ) -> list[Action]:
        """
        Generate full candidate action set for the current decision cycle (Contract 4).

        If no active resting order:
            Returns WAIT + PLACE_PASSIVE_BEST + PLACE_PASSIVE_IMPROVE + PLACE_AGGRESSIVE_CROSS.
        If active resting order:
            Returns WAIT + KEEP_EXISTING + CANCEL_EXISTING + CANCEL_AND_REPRICE_PASSIVE
                    + CANCEL_AND_CROSS.

        Quantities for PLACE_* clipped by SafetyChecks.clip_order_qty().
        Quantities for KEEP/CANCEL/WAIT are 0.
        """
        if state is None:
            return []

        try:
            from execution.safety_checks import SafetyChecks
        except ImportError:
            SafetyChecks = None

        oid = getattr(po, 'order_id', None)
        active_orders = state_machine.get_active_orders(oid) if state_machine and oid else []
        has_resting = len(active_orders) > 0

        lot = po.lot_size()
        if lot <= 0:
            return []

        bid1 = state.get('bid1_price', 0.0)
        ask1 = state.get('ask1_price', 0.0)
        if bid1 <= 0 or ask1 <= 0:
            return []

        # WAIT action is always included
        wait_action = Action(
            action_type=ActionType.WAIT,
            order_price=0.0, order_qty=0,
            price_minus_bid1_ticks=0.0, price_minus_ask1_ticks=0.0,
            wait_horizon_sec=5,
        )

        repair_mode = state.get('execution_mode') == 'COMPLETION_REPAIR'
        repair_qty_mult = float(config.get('repair_qty_multiplier', 1.5 if repair_mode else 1.0))

        if not has_resting:
            # No resting order: generate WAIT + 3 placement actions
            # Compute placement quantity using same logic as generate()
            shortfall = ledger.available_to_send_qty if ledger else int(
                state.get('remaining_qty', 0))
            if shortfall <= 0:
                return [wait_action]

            opp_depth1 = state.get('opp_depth_1', 0)
            trade_vol_10s = state.get('trade_volume_10s', 0)
            k_depth = float(config.get('k_depth', 0.5))
            k_flow  = float(config.get('k_flow',  0.15))
            liquidity_budget = int(k_depth * opp_depth1 + k_flow * trade_vol_10s)
            max_child = int(config.get('max_child_vol', shortfall))
            raw_qty = min(shortfall, max_child, max(liquidity_budget, lot))
            if repair_mode:
                raw_qty = min(max_child, int(raw_qty * repair_qty_mult))
            raw_qty = (raw_qty // lot) * lot

            if SafetyChecks and ledger:
                child_qty = SafetyChecks.clip_order_qty(raw_qty, ledger, lot)
            else:
                child_qty = raw_qty

            if child_qty < lot:
                return [wait_action]

            side = po.side
            actions = [wait_action]
            for atype in [ActionType.PLACE_PASSIVE_BEST, ActionType.PLACE_PASSIVE_IMPROVE,
                          ActionType.PLACE_AGGRESSIVE_CROSS]:
                price = self._compute_price(atype, bid1, ask1, side)
                pmb = (price - bid1) / _TICK_SIZE
                pma = (price - ask1) / _TICK_SIZE
                actions.append(Action(
                    action_type=atype,
                    order_price=round(price, 4),
                    order_qty=child_qty,
                    price_minus_bid1_ticks=round(pmb, 4),
                    price_minus_ask1_ticks=round(pma, 4),
                    wait_horizon_sec=5,
                ))
            return actions

        else:
            # Resting order exists: generate WAIT + resting management actions
            active_order = active_orders[0]
            cancel_cl_id = active_order.get('cl_id', None)

            # Compute repriced quantities for CANCEL_AND_* actions
            shortfall = ledger.available_to_send_qty if ledger else 0
            side = po.side
            opp_depth1 = state.get('opp_depth_1', 0)
            trade_vol_10s = state.get('trade_volume_10s', 0)
            k_depth = float(config.get('k_depth', 0.5))
            k_flow  = float(config.get('k_flow',  0.15))
            liquidity_budget = int(k_depth * opp_depth1 + k_flow * trade_vol_10s)
            max_child = int(config.get('max_child_vol', max(shortfall, lot)))
            raw_qty = min(max(shortfall, lot), max_child, max(liquidity_budget, lot))
            if repair_mode:
                raw_qty = min(max_child, int(raw_qty * repair_qty_mult))
            raw_qty = (raw_qty // lot) * lot

            if SafetyChecks and ledger:
                reprice_qty = SafetyChecks.clip_order_qty(raw_qty, ledger, lot)
            else:
                reprice_qty = raw_qty
            if reprice_qty < lot:
                reprice_qty = lot

            actions = [wait_action]

            # KEEP_EXISTING
            actions.append(Action(
                action_type=ActionType.KEEP_EXISTING,
                order_price=float(active_order.get('order_price', 0.0)),
                order_qty=int(active_order.get('remaining_qty',
                              active_order.get('requested_qty', 0))),
                price_minus_bid1_ticks=0.0,
                price_minus_ask1_ticks=0.0,
                wait_horizon_sec=5,
                cancel_target_cl_id=None,
            ))

            # CANCEL_EXISTING
            actions.append(Action(
                action_type=ActionType.CANCEL_EXISTING,
                order_price=0.0, order_qty=0,
                price_minus_bid1_ticks=0.0, price_minus_ask1_ticks=0.0,
                wait_horizon_sec=0,
                cancel_target_cl_id=cancel_cl_id,
            ))

            # CANCEL_AND_REPRICE_PASSIVE
            p_passive = self._compute_price(ActionType.PLACE_PASSIVE_BEST, bid1, ask1, side)
            actions.append(Action(
                action_type=ActionType.CANCEL_AND_REPRICE_PASSIVE,
                order_price=round(p_passive, 4),
                order_qty=reprice_qty,
                price_minus_bid1_ticks=round((p_passive - bid1) / _TICK_SIZE, 4),
                price_minus_ask1_ticks=round((p_passive - ask1) / _TICK_SIZE, 4),
                wait_horizon_sec=5,
                cancel_target_cl_id=cancel_cl_id,
            ))

            # CANCEL_AND_CROSS
            p_cross = self._compute_price(ActionType.PLACE_AGGRESSIVE_CROSS, bid1, ask1, side)
            actions.append(Action(
                action_type=ActionType.CANCEL_AND_CROSS,
                order_price=round(p_cross, 4),
                order_qty=reprice_qty,
                price_minus_bid1_ticks=round((p_cross - bid1) / _TICK_SIZE, 4),
                price_minus_ask1_ticks=round((p_cross - ask1) / _TICK_SIZE, 4),
                wait_horizon_sec=2,
                cancel_target_cl_id=cancel_cl_id,
            ))

            return actions

    @staticmethod
    def _compute_price(action_type: str, bid1: float, ask1: float, side: int) -> float:
        tick = _TICK_SIZE
        if side == 1:   # buy
            if action_type in (ActionType.PASSIVE_BEST, ActionType.PLACE_PASSIVE_BEST):
                return bid1
            elif action_type in (ActionType.PASSIVE_IMPROVE, ActionType.PLACE_PASSIVE_IMPROVE):
                return bid1 + tick
            elif action_type in (ActionType.AGGRESSIVE_CROSS, ActionType.PLACE_AGGRESSIVE_CROSS):
                return ask1
            else:  # AGGRESSIVE_PLUS
                return ask1 + tick
        else:           # sell
            if action_type in (ActionType.PASSIVE_BEST, ActionType.PLACE_PASSIVE_BEST):
                return ask1
            elif action_type in (ActionType.PASSIVE_IMPROVE, ActionType.PLACE_PASSIVE_IMPROVE):
                return ask1 - tick
            elif action_type in (ActionType.AGGRESSIVE_CROSS, ActionType.PLACE_AGGRESSIVE_CROSS):
                return bid1
            else:  # AGGRESSIVE_PLUS
                return max(bid1 - tick, tick)
