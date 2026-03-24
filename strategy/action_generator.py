"""
Action dataclass and ActionGenerator for Adaptive TWAP v1 (Pulse).

Defines the 4 candidate action types and generates them from a state dict.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    pass


# ---------------------------------------------------------------------------
# ActionType constants
# ---------------------------------------------------------------------------

class ActionType:
    PASSIVE_BEST      = "PASSIVE_BEST"
    PASSIVE_IMPROVE   = "PASSIVE_IMPROVE"
    AGGRESSIVE_CROSS  = "AGGRESSIVE_CROSS"
    AGGRESSIVE_PLUS   = "AGGRESSIVE_PLUS"

    ALL = [PASSIVE_BEST, PASSIVE_IMPROVE, AGGRESSIVE_CROSS, AGGRESSIVE_PLUS]


# ---------------------------------------------------------------------------
# Action dataclass
# ---------------------------------------------------------------------------

@dataclass
class Action:
    action_type: str            # One of ActionType constants
    order_price: float          # Limit price (yuan)
    order_qty: int              # Shares, rounded to lot
    price_minus_bid1_ticks: float
    price_minus_ask1_ticks: float
    wait_horizon_sec: int = 5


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

    @staticmethod
    def _compute_price(action_type: str, bid1: float, ask1: float, side: int) -> float:
        tick = _TICK_SIZE
        if side == 1:   # buy
            if action_type == ActionType.PASSIVE_BEST:
                return bid1
            elif action_type == ActionType.PASSIVE_IMPROVE:
                return bid1 + tick
            elif action_type == ActionType.AGGRESSIVE_CROSS:
                return ask1
            else:  # AGGRESSIVE_PLUS
                return ask1 + tick
        else:           # sell
            if action_type == ActionType.PASSIVE_BEST:
                return ask1
            elif action_type == ActionType.PASSIVE_IMPROVE:
                return ask1 - tick
            elif action_type == ActionType.AGGRESSIVE_CROSS:
                return bid1
            else:  # AGGRESSIVE_PLUS
                return max(bid1 - tick, tick)
