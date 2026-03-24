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
    ) -> Optional[dict]:
        """
        Returns state dict (see data-model.md §1) or None if tick unavailable.
        Uses only data from t <= now (no future leakage).
        """
        tick = latest_tick.get(po.symbol)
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
        ret_features = self._compute_return_features(po.symbol, now, mid, recent_trades)
        state.update(ret_features)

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
    def _compute_return_features(symbol: str, now: datetime, mid: float,
                                  recent_trades: list[dict]) -> dict:
        """
        Compute rolling price returns and volume features from recent_trades.
        recent_trades: list of dicts with keys 'trade_time' (datetime),
                       'price' (float yuan), 'volume' (int), 'direction' (int 1/-1).
        All windows use only trades with trade_time < now.
        """
        windows = [1, 3, 5, 10]
        ret: dict = {}

        # Collect mids at each window boundary for return computation
        # We approximate past mid from the trade prices in recent_trades
        # (The real implementation should keep a mid price history buffer;
        #  here we degrade gracefully to 0 if history insufficient.)
        for w in windows:
            trades_in_w = [
                t for t in recent_trades
                if (now - t['trade_time']).total_seconds() <= w
                and t['trade_time'] < now
            ]
            # ret_Xs: mid price return in bp over last Xs
            # Use earliest trade price in window as proxy for mid at (now-w)
            if trades_in_w and mid > 0:
                earliest_price = float(trades_in_w[0].get('price', mid))
                ret_bp = (mid - earliest_price) / max(earliest_price, _EPS) * 10000.0
            else:
                ret_bp = 0.0
            ret[f'ret_{w}s'] = float(ret_bp)

        # Realized volatility (std of bp returns over window ticks)
        for w in [10, 30]:
            trades_in_w = [
                t for t in recent_trades
                if (now - t['trade_time']).total_seconds() <= w
                and t['trade_time'] < now
            ]
            prices = [float(t.get('price', mid)) for t in trades_in_w]
            if len(prices) >= 2 and mid > 0:
                import statistics
                bp_prices = [p / mid * 10000.0 for p in prices]
                vol_bp = statistics.stdev(bp_prices)
            else:
                vol_bp = 0.0
            ret[f'vol_{w}s'] = float(vol_bp)

        # Trade volume and signed imbalance
        for w in [3, 10]:
            trades_in_w = [
                t for t in recent_trades
                if (now - t['trade_time']).total_seconds() <= w
                and t['trade_time'] < now
            ]
            total_vol  = sum(int(t.get('volume', 0)) for t in trades_in_w)
            buy_vol    = sum(int(t.get('volume', 0)) for t in trades_in_w if t.get('direction', 0) == 1)
            sell_vol   = sum(int(t.get('volume', 0)) for t in trades_in_w if t.get('direction', 0) == -1)
            signed_imb = (buy_vol - sell_vol) / max(total_vol, 1)
            ret[f'trade_volume_{w}s']       = int(total_vol)
            ret[f'signed_trade_imb_{w}s']   = float(signed_imb)

        return ret
