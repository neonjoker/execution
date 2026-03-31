"""
StateBuilder — builds the state dict used by both online inference and offline
dataset construction.

Contract 1: StateBuilder.build(po, now, latest_tick, active_pending_qty,
                                recent_trades, trading_date) -> dict | None

Returns None if bid1/ask1 unavailable or invalid (≤ 0).
All float fields are in natural units (yuan, shares, bp).
"""

from __future__ import annotations

from datetime import datetime, date
from typing import Optional

from features.regime_builder import RegimeBuilder
from features.working_order_builder import WorkingOrderBuilder


_EPS = 1e-8

# Trading-hour boundaries (minutes since midnight)
_OPEN_START   = 9 * 60 + 30   # 09:30
_OPEN_END     = 11 * 60 + 30  # 11:30
_CLOSE_START  = 13 * 60 + 0   # 13:00
_CLOSE_END    = 15 * 60 + 0   # 15:00


class StateBuilder:
    """
    Single source of truth for feature computation (online and offline).
    Instantiate once and call build() per order per timer tick.
    """

    def build(
        self,
        po,
        now: datetime,
        latest_tick: dict,          # symbol → tick snapshot
        active_pending_qty: int,
        recent_trades: list[dict],  # StepTrade dicts in rolling window
        trading_date: datetime,
        ledger=None,                # InventoryLedger (v1.2, optional)
        state_machine=None,         # OrderStateMachine (v1.2, optional)
        recent_orders: list = None, # StepOrder events in rolling window (v1.2, optional)
        recent_fill_qty_10s: int = 0,
    ) -> Optional[dict]:
        """
        Returns state dict (see data-model.md §1) or None if tick unavailable.
        Uses only data from t <= now (no future leakage).
        """
        tick = latest_tick.get(po.symbol)
        now_ts = now.timestamp()
        if tick is None:
            return None

        bid_prices = tick.get('bid_price', [])
        ask_prices = tick.get('ask_price', [])
        bid_sizes  = tick.get('bid_vol',   [])
        ask_sizes  = tick.get('ask_vol',   [])

        bid1 = float(bid_prices[0]) / 10000.0 if len(bid_prices) > 0 else 0.0
        ask1 = float(ask_prices[0]) / 10000.0 if len(ask_prices) > 0 else 0.0

        if bid1 <= 0 or ask1 <= 0:
            return None

        # Convert all bid/ask prices and sizes to natural units
        def _price(lst, i): return float(lst[i]) / 10000.0 if i < len(lst) else 0.0
        def _size(lst, i):  return int(lst[i]) if i < len(lst) else 0

        state: dict = {}

        # ── 1. Parent order state ────────────────────────────────────────────
        total_sec = self._total_exec_sec(po)
        elapsed_sec = po.elapsed_trading_seconds(now)
        remaining_sec = max(0.0, total_sec - elapsed_sec)
        time_ratio = elapsed_sec / max(total_sec, 1.0)
        time_ratio = min(1.0, max(0.0, time_ratio))

        target_qty  = int(po.total_volume)
        filled_qty  = int(po.filled_volume)
        remaining_qty = max(0, target_qty - filled_qty)
        completion_ratio = filled_qty / max(target_qty, 1)

        baseline_target = target_qty * time_ratio
        schedule_gap_qty = int(filled_qty + active_pending_qty - baseline_target)
        schedule_gap_ratio = schedule_gap_qty / max(target_qty, 1)

        remaining_rate = remaining_qty / max(remaining_sec, 1.0)
        required_rate_to_complete = remaining_rate
        recent_fill_qty_10s = max(0, int(recent_fill_qty_10s))
        expected_fill_need_10s = max(required_rate_to_complete * 10.0, _EPS)
        if recent_fill_qty_10s > 0:
            recent_fill_progress_ratio = recent_fill_qty_10s / expected_fill_need_10s
        else:
            recent_fill_progress_ratio = min(1.0, completion_ratio / max(time_ratio, _EPS))
        high_pressure_flag = 0

        state.update({
            'side':                int(po.side),
            'target_qty':          target_qty,
            'filled_qty':          filled_qty,
            'active_pending_qty':  int(active_pending_qty),
            'remaining_qty':       remaining_qty,
            'elapsed_sec':         float(elapsed_sec),
            'remaining_sec':       float(remaining_sec),
            'time_ratio':          float(time_ratio),
            'completion_ratio':    float(completion_ratio),
            'schedule_gap_qty':    int(schedule_gap_qty),
            'schedule_gap_ratio':  float(schedule_gap_ratio),
            'remaining_rate':      float(remaining_rate),
            'remaining_trading_sec': float(remaining_sec),
            'required_rate_to_complete': float(required_rate_to_complete),
            'recent_fill_qty_10s': int(recent_fill_qty_10s),
            'recent_fill_progress_ratio': float(recent_fill_progress_ratio),
            'high_pressure_flag': int(high_pressure_flag),
        })

        # ── 2. Order book state ──────────────────────────────────────────────
        bid1s = _size(bid_sizes, 0)
        ask1s = _size(ask_sizes, 0)
        mid   = (bid1 + ask1) / 2.0
        spread = ask1 - bid1
        spread_bp = spread / mid * 10000.0 if mid > 0 else 0.0

        denom_micro = bid1s + ask1s + _EPS
        microprice  = (ask1 * bid1s + bid1 * ask1s) / denom_micro

        imb_l1 = (bid1s - ask1s) / (bid1s + ask1s + _EPS)

        bid3 = sum(_size(bid_sizes, i) for i in range(3))
        ask3 = sum(_size(ask_sizes, i) for i in range(3))
        imb_l3 = (bid3 - ask3) / (bid3 + ask3 + _EPS)

        bid5 = sum(_size(bid_sizes, i) for i in range(5))
        ask5 = sum(_size(ask_sizes, i) for i in range(5))
        imb_l5 = (bid5 - ask5) / (bid5 + ask5 + _EPS)

        # same/opp depth relative to order side
        if po.side == 1:  # buy: same=bid, opp=ask
            same_depth_1 = bid1s
            opp_depth_1  = ask1s
            same_depth_5 = bid5
            opp_depth_5  = ask5
        else:             # sell: same=ask, opp=bid
            same_depth_1 = ask1s
            opp_depth_1  = bid1s
            same_depth_5 = ask5
            opp_depth_5  = bid5

        state.update({
            'bid1_price': bid1,
            'bid2_price': _price(bid_prices, 1),
            'bid3_price': _price(bid_prices, 2),
            'bid4_price': _price(bid_prices, 3),
            'bid5_price': _price(bid_prices, 4),
            'ask1_price': ask1,
            'ask2_price': _price(ask_prices, 1),
            'ask3_price': _price(ask_prices, 2),
            'ask4_price': _price(ask_prices, 3),
            'ask5_price': _price(ask_prices, 4),
            'bid1_size':  bid1s,
            'bid2_size':  _size(bid_sizes, 1),
            'bid3_size':  _size(bid_sizes, 2),
            'bid4_size':  _size(bid_sizes, 3),
            'bid5_size':  _size(bid_sizes, 4),
            'ask1_size':  ask1s,
            'ask2_size':  _size(ask_sizes, 1),
            'ask3_size':  _size(ask_sizes, 2),
            'ask4_size':  _size(ask_sizes, 3),
            'ask5_size':  _size(ask_sizes, 4),
            'mid':        float(mid),
            'spread':     float(spread),
            'spread_bp':  float(spread_bp),
            'microprice': float(microprice),
            'imb_l1':     float(imb_l1),
            'imb_l3':     float(imb_l3),
            'imb_l5':     float(imb_l5),
            'same_depth_1': int(same_depth_1),
            'opp_depth_1':  int(opp_depth_1),
            'same_depth_5': int(same_depth_5),
            'opp_depth_5':  int(opp_depth_5),
        })

        # ── 3. Short-term market features ────────────────────────────────────
        trade_features = self._compute_all_trade_features(now_ts, mid, recent_trades)
        state.update(trade_features)

        # ── 4. Intraday context ──────────────────────────────────────────────
        minute_of_day = (now.hour * 60 + now.minute) - _OPEN_START
        is_open_first_30m      = int(minute_of_day < 30)
        is_close_last_30m      = int(now.hour * 60 + now.minute >= _CLOSE_END - 30)
        is_after_lunch_first_15m = int(
            _CLOSE_START <= now.hour * 60 + now.minute < _CLOSE_START + 15
        )
        window_end = min(po.end_time,
                         trading_date.replace(hour=14, minute=57, second=0, microsecond=0))
        distance_to_end_sec   = max(0.0, (window_end - now).total_seconds())
        distance_to_close_sec = max(0.0, (
            trading_date.replace(hour=15, minute=0, second=0, microsecond=0) - now
        ).total_seconds())

        state.update({
            'minute_of_day':            int(minute_of_day),
            'is_open_first_30m':        is_open_first_30m,
            'is_close_last_30m':        is_close_last_30m,
            'is_after_lunch_first_15m': is_after_lunch_first_15m,
            'distance_to_end_sec':      float(distance_to_end_sec),
            'distance_to_close_sec':    float(distance_to_close_sec),
        })

        # ── v1.2 extensions ──────────────────────────────────────────────────

        # §3b Ledger summary
        if ledger is not None:
            state.update({
                'cum_filled_qty':        ledger.cum_filled_qty,
                'live_working_qty':      ledger.live_working_qty,
                'cancel_pending_qty':    ledger.cancel_pending_qty,
                'available_to_send_qty': ledger.available_to_send_qty,
            })

        # §3c Extended trade-flow (from recent_trades) — merged into _compute_all_trade_features

        # §3d Order-flow features (from recent_orders / StepOrder events)
        if recent_orders is not None:
            order_flow = self._compute_order_flow_features(now_ts, recent_orders)
            state.update(order_flow)
        else:
            state.update({
                'add_buy_volume_3s':    0,
                'add_sell_volume_3s':   0,
                'cancel_buy_volume_3s': 0,
                'cancel_sell_volume_3s': 0,
                'cancel_to_add_ratio_3s': 0.0,
            })

        # §3e Resting order features
        if state_machine is not None:
            oid = getattr(po, 'order_id', None)
            tick_for_resting = latest_tick.get(po.symbol)
            resting_feats = WorkingOrderBuilder.build(
                oid, state_machine, now, tick_for_resting, target_qty=target_qty, side=int(po.side))
            # Fill in working_qty_ratio_to_parent
            remaining_qty_resting = resting_feats.get('active_order_remaining_qty', 0)
            resting_feats['working_qty_ratio_to_parent'] = (
                remaining_qty_resting / max(target_qty, 1)
            )
            state.update(resting_feats)
        else:
            state.update({
                'active_order_exists': 0,
                'active_order_age_sec': 0.0,
                'active_order_price': 0.0,
                'active_order_qty': 0,
                'active_order_remaining_qty': 0,
                'active_partial_fill_ratio': 0.0,
                'active_order_price_offset_ticks': 0.0,
                'is_still_best': 0,
                'levels_behind_best': 0,
                'time_since_last_fill_sec': 0.0,
                'working_qty_ratio_to_parent': 0.0,
                'working_qty_ratio_to_depth1': 0.0,
                'active_order_stale_score': 0.0,
                'active_order_lost_priority_score': 0.0,
            })

        # §3f Regime features
        tail_seconds = 180.0  # default; caller may override via config
        window_end = min(po.end_time,
                         trading_date.replace(hour=14, minute=57, second=0, microsecond=0))
        tail_start = window_end.timestamp() - tail_seconds
        tail_window_flag = int(now_ts >= tail_start)

        now_min = now.hour * 60 + now.minute
        pre_lunch_flag  = int(11 * 60 <= now_min < 11 * 60 + 30)
        post_lunch_flag = int(13 * 60 <= now_min < 13 * 60 + 15)
        microprice_minus_mid_bp = float((state.get('microprice', mid) - mid) / max(mid, _EPS) * 10000.0)

        state.update({
            'tail_window_flag':        tail_window_flag,
            'pre_lunch_flag':          pre_lunch_flag,
            'post_lunch_flag':         post_lunch_flag,
            'microprice_minus_mid_bp': microprice_minus_mid_bp,
        })

        state.update(RegimeBuilder.build(state))

        # v1.3 refine derived pressure / keep hints after all components are available
        if state.get('active_order_exists', 0):
            stale_score = float(state.get('active_order_stale_score', 0.0))
            lost_priority = float(state.get('active_order_lost_priority_score', 0.0))
            state['keep_value_hint'] = max(
                0.0,
                1.0 - stale_score - lost_priority * 0.5 - max(0.0, -schedule_gap_ratio)
            )
        else:
            state['keep_value_hint'] = 0.0
        repair_activation_time_ratio = 0.82
        state['high_pressure_flag'] = int(
            (
                time_ratio >= repair_activation_time_ratio
                and schedule_gap_ratio <= -0.08
            )
            or (
                state['tail_window_flag']
                and schedule_gap_ratio <= -0.03
                and remaining_qty > 0
            )
            or (
                time_ratio >= repair_activation_time_ratio
                and state.get('active_order_exists', 0)
                and state.get('active_order_stale_score', 0.0) >= 0.9
                and schedule_gap_ratio <= -0.02
            )
        )

        return state

    # ─── helpers ────────────────────────────────────────────────────────────

    @staticmethod
    def _total_exec_sec(po) -> float:
        """Total trading seconds in parent order window."""
        try:
            return po.trading_seconds()
        except Exception:
            return max(1.0, (po.end_time - po.start_time).total_seconds())

    @staticmethod
    def _compute_all_trade_features(now_ts: float, mid: float,
                                     recent_trades: list) -> dict:
        """Single-pass computation of all trade-derived features (A2+A3+B3)."""
        # Accumulators — iterate oldest→newest (deque is oldest-first)
        first_1s = first_3s = first_5s = first_10s = None
        prices_10s: list = []
        prices_30s: list = []

        all_vol_3s = buy_vol_3s = sell_vol_3s = 0
        all_vol_10s = buy_vol_10s = sell_vol_10s = 0
        buy_vol_1s = sell_vol_1s = 0
        buy_vol_5s = sell_vol_5s = 0
        count_3s = count_5s = 0
        price_devs_3s: list = []

        for t in recent_trades:
            tt = t['trade_time']
            t_ts = tt.timestamp() if hasattr(tt, 'timestamp') else float(tt)
            if t_ts >= now_ts:
                continue
            age = now_ts - t_ts
            if age > 30:
                continue

            price     = float(t.get('price', mid))
            vol       = int(t.get('volume', 0))
            direction = int(t.get('direction', 0))

            prices_30s.append(price)

            if age <= 10:
                if first_10s is None:
                    first_10s = price
                prices_10s.append(price)
                all_vol_10s += vol
                if direction == 1:
                    buy_vol_10s += vol
                elif direction == -1:
                    sell_vol_10s += vol

            if age <= 5:
                if first_5s is None:
                    first_5s = price
                count_5s += 1
                if direction == 1:
                    buy_vol_5s += vol
                elif direction == -1:
                    sell_vol_5s += vol

            if age <= 3:
                if first_3s is None:
                    first_3s = price
                count_3s += 1
                all_vol_3s += vol
                if direction == 1:
                    buy_vol_3s += vol
                elif direction == -1:
                    sell_vol_3s += vol
                if mid > 0:
                    price_devs_3s.append((price - mid) / mid * 10000.0)

            if age <= 1:
                if first_1s is None:
                    first_1s = price
                if direction == 1:
                    buy_vol_1s += vol
                elif direction == -1:
                    sell_vol_1s += vol

        # Returns
        def _ret_bp(first, mid_p):
            if first and mid_p > 0:
                return (mid_p - first) / max(first, _EPS) * 10000.0
            return 0.0

        # Volatility (stdev of bp prices)
        def _vol_bp(prices, mid_p):
            n = len(prices)
            if n < 2 or mid_p <= 0:
                return 0.0
            bp = [p / mid_p * 10000.0 for p in prices]
            mean = sum(bp) / n
            var  = sum((x - mean) ** 2 for x in bp) / (n - 1)
            return var ** 0.5

        return {
            # from _compute_return_features
            'ret_1s':                  float(_ret_bp(first_1s,  mid)),
            'ret_3s':                  float(_ret_bp(first_3s,  mid)),
            'ret_5s':                  float(_ret_bp(first_5s,  mid)),
            'ret_10s':                 float(_ret_bp(first_10s, mid)),
            'vol_10s':                 float(_vol_bp(prices_10s, mid)),
            'vol_30s':                 float(_vol_bp(prices_30s, mid)),
            'trade_volume_3s':         int(all_vol_3s),
            'signed_trade_imb_3s':     float((buy_vol_3s - sell_vol_3s) / max(all_vol_3s, 1)),
            'trade_volume_10s':        int(all_vol_10s),
            'signed_trade_imb_10s':    float((buy_vol_10s - sell_vol_10s) / max(all_vol_10s, 1)),
            # from _compute_extended_trade_features
            'trade_count_3s':          int(count_3s),
            'trade_count_5s':          int(count_5s),
            'signed_trade_imb_1s':     float((buy_vol_1s - sell_vol_1s) / max(buy_vol_1s + sell_vol_1s, 1)),
            'signed_trade_imb_5s':     float((buy_vol_5s - sell_vol_5s) / max(buy_vol_5s + sell_vol_5s, 1)),
            'avg_trade_price_dev_mid_3s': float(sum(price_devs_3s) / len(price_devs_3s)) if price_devs_3s else 0.0,
        }

    @staticmethod
    def _compute_order_flow_features(now_ts: float,
                                      recent_orders: list) -> dict:
        """Compute §3d order-flow features from StepOrder events."""
        cutoff = now_ts - 3.0
        add_buy = add_sell = cancel_buy = cancel_sell = 0

        for e in recent_orders:
            ts = e.get('ts')
            if ts is None:
                continue
            ts_epoch = ts.timestamp() if hasattr(ts, 'timestamp') else float(ts)
            if ts_epoch < cutoff or ts_epoch >= now_ts:
                continue
            qty  = int(e.get('qty', 0))
            side = int(e.get('side', 0))
            is_add = bool(e.get('is_add', True))

            if is_add:
                if side == 1:
                    add_buy += qty
                elif side == -1:
                    add_sell += qty
            else:
                if side == 1:
                    cancel_buy += qty
                elif side == -1:
                    cancel_sell += qty

        total_add    = add_buy + add_sell
        total_cancel = cancel_buy + cancel_sell
        cancel_to_add = total_cancel / (total_add + _EPS)

        return {
            'add_buy_volume_3s':      add_buy,
            'add_sell_volume_3s':     add_sell,
            'cancel_buy_volume_3s':   cancel_buy,
            'cancel_sell_volume_3s':  cancel_sell,
            'cancel_to_add_ratio_3s': float(cancel_to_add),
        }
