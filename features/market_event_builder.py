"""
MarketEventBuilder — rolling per-symbol order-flow (StepOrder) and trade-flow buffers.

Computes order-flow features (data-model.md §3d) from 逐笔委托 (type==48) events.
SH: ord_type 65='A' add, 68='D' delete.
SZ: all type==48 are add orders; cancels come via type==49 trade_flag='4'.

Session boundaries reset buffers at lunch break and market open.
"""

from __future__ import annotations

import logging
from collections import defaultdict, deque
from datetime import datetime, timedelta
from typing import Optional

logger = logging.getLogger(__name__)

_EPS = 1e-8

# Session boundary minutes since midnight
_MORNING_END_MIN   = 11 * 60 + 30  # 11:30
_AFTERNOON_START_MIN = 13 * 60 + 0  # 13:00
_BUFFER_MAX_SEC = 60  # keep at most 60s of history


class MarketEventBuilder:
    """
    Per-symbol rolling deque buffers for StepOrder and StepTrade events.
    Instantiate once in TwapStrategy.__init__ for adaptive mode.
    """

    def __init__(self, trading_date: datetime) -> None:
        self._trading_date = trading_date
        # Per-symbol buffers
        # step_orders: {symbol: deque of {'ts': datetime, 'side': int, 'qty': int, 'is_add': bool}}
        self._step_orders: dict[str, deque] = defaultdict(deque)
        # sz_cancels: {symbol: deque of {'ts': datetime, 'side': int, 'qty': int}}
        self._sz_cancels: dict[str, deque] = defaultdict(deque)
        # step_trades: {symbol: deque of {'ts': datetime, 'direction': int, 'qty': int}}
        self._step_trades: dict[str, deque] = defaultdict(deque)

        # Last seen minute per symbol for session reset detection
        self._last_minute: dict[str, int] = {}

    # ── Ingest methods ────────────────────────────────────────────────────────

    def on_step_order(self, symbol: str, tick_data: dict) -> None:
        """
        Process a StepOrder event (type==48).
        SH: ord_type 65='A' add, 68='D' delete.
        SZ: all type==48 treated as add.
        """
        ts = self._parse_ts(symbol, tick_data)
        if ts is None:
            return

        self._maybe_reset(symbol, ts)

        qty = int(tick_data.get('qty', tick_data.get('volume', 0)))
        if qty <= 0:
            return

        # Determine if add or delete (SH only)
        is_sh = symbol.startswith('SH.')
        if is_sh:
            ord_type_raw = tick_data.get('ord_type', tick_data.get('order_type', 65))
            if isinstance(ord_type_raw, bytes):
                ord_type = ord_type_raw[0] if ord_type_raw else 65
            else:
                ord_type = int(ord_type_raw)
            is_add = (ord_type == 65)   # 'A' = 65
        else:
            is_add = True  # SZ: all type==48 are add orders

        # Determine side from bid/ask or order direction field
        side = self._parse_side(tick_data)

        buf = self._step_orders[symbol]
        buf.append({'ts': ts, 'side': side, 'qty': qty, 'is_add': is_add})
        self._prune(buf, ts)

    def on_sz_cancel(self, symbol: str, tick_data: dict) -> None:
        """
        Process a SZ cancel record (type==49 trade_flag=='4').
        Routes to cancel-flow buffer, NOT trade-flow.
        """
        ts = self._parse_ts(symbol, tick_data)
        if ts is None:
            return

        self._maybe_reset(symbol, ts)

        qty = int(tick_data.get('qty', tick_data.get('volume', 0)))
        if qty <= 0:
            return

        side = self._parse_side(tick_data)

        buf = self._sz_cancels[symbol]
        buf.append({'ts': ts, 'side': side, 'qty': qty})
        self._prune(buf, ts)

    def on_step_trade(self, symbol: str, tick_data: dict) -> None:
        """Process a normal step trade event (type==49, non-cancel)."""
        ts = self._parse_ts(symbol, tick_data)
        if ts is None:
            return

        self._maybe_reset(symbol, ts)

        qty = int(tick_data.get('qty', tick_data.get('volume', 0)))
        if qty <= 0:
            return

        direction = self._parse_direction(symbol, tick_data)

        buf = self._step_trades[symbol]
        buf.append({'ts': ts, 'direction': direction, 'qty': qty})
        self._prune(buf, ts)

    # ── Feature extraction ────────────────────────────────────────────────────

    def get_features(self, symbol: str, now: datetime) -> dict:
        """
        Returns dict with order-flow features over 3s window (data-model.md §3d).
        Fields: add_buy_volume_3s, add_sell_volume_3s, cancel_buy_volume_3s,
                cancel_sell_volume_3s, cancel_to_add_ratio_3s
        """
        cutoff = now - timedelta(seconds=3)

        add_buy = 0
        add_sell = 0
        for e in self._step_orders.get(symbol, []):
            if e['ts'] >= cutoff and e['ts'] < now and e.get('is_add', True):
                if e['side'] == 1:
                    add_buy += e['qty']
                elif e['side'] == -1:
                    add_sell += e['qty']

        # SH deletes go to cancel; SZ cancels in separate buffer
        cancel_buy = 0
        cancel_sell = 0
        for e in self._step_orders.get(symbol, []):
            if e['ts'] >= cutoff and e['ts'] < now and not e.get('is_add', True):
                if e['side'] == 1:
                    cancel_buy += e['qty']
                elif e['side'] == -1:
                    cancel_sell += e['qty']
        for e in self._sz_cancels.get(symbol, []):
            if e['ts'] >= cutoff and e['ts'] < now:
                if e['side'] == 1:
                    cancel_buy += e['qty']
                elif e['side'] == -1:
                    cancel_sell += e['qty']

        total_add = add_buy + add_sell
        total_cancel = cancel_buy + cancel_sell
        cancel_to_add_ratio = total_cancel / (total_add + _EPS)

        return {
            'add_buy_volume_3s':       add_buy,
            'add_sell_volume_3s':      add_sell,
            'cancel_buy_volume_3s':    cancel_buy,
            'cancel_sell_volume_3s':   cancel_sell,
            'cancel_to_add_ratio_3s':  float(cancel_to_add_ratio),
        }

    def get_order_events(self, symbol: str, now: datetime) -> list[dict]:
        """Return recent StepOrder + SZ cancel events for StateBuilder.build() consumption."""
        cutoff = now - timedelta(seconds=_BUFFER_MAX_SEC)
        events = [e for e in self._step_orders.get(symbol, [])
                  if e['ts'] >= cutoff and e['ts'] < now]
        for e in self._sz_cancels.get(symbol, []):
            if e['ts'] >= cutoff and e['ts'] < now:
                events.append({'ts': e['ts'], 'side': e['side'], 'qty': e['qty'], 'is_add': False})
        return events

    def get_trade_features(self, symbol: str, now: datetime, window_sec: int = 10) -> dict:
        """Return rolling trade-flow aggregates for reuse by runtime and offline tooling."""
        cutoff = now - timedelta(seconds=window_sec)
        buy_qty = 0
        sell_qty = 0
        trade_count = 0
        for e in self._step_trades.get(symbol, []):
            if e['ts'] < cutoff or e['ts'] >= now:
                continue
            trade_count += 1
            if e['direction'] == 1:
                buy_qty += e['qty']
            elif e['direction'] == -1:
                sell_qty += e['qty']
        total_qty = buy_qty + sell_qty
        return {
            f'trade_volume_{window_sec}s': int(total_qty),
            f'buy_trade_volume_{window_sec}s': int(buy_qty),
            f'sell_trade_volume_{window_sec}s': int(sell_qty),
            f'trade_count_{window_sec}s': int(trade_count),
            f'signed_trade_imb_{window_sec}s': float((buy_qty - sell_qty) / (total_qty + _EPS)),
        }

    def get_event_snapshot(self, symbol: str, now: datetime) -> dict:
        """Combined order/trade cache snapshot used by v1.3 diagnostics."""
        snapshot = self.get_features(symbol, now)
        snapshot.update(self.get_trade_features(symbol, now, window_sec=10))
        snapshot['recent_order_events'] = len(self.get_order_events(symbol, now))
        return snapshot

    # ── Session reset ─────────────────────────────────────────────────────────

    def _maybe_reset(self, symbol: str, ts: datetime) -> None:
        """Reset buffers if we cross a session boundary (lunch/market open)."""
        minute = ts.hour * 60 + ts.minute
        last_min = self._last_minute.get(symbol, -1)

        crossed_lunch = (last_min < _MORNING_END_MIN <= minute
                         or last_min < _AFTERNOON_START_MIN <= minute)
        if crossed_lunch:
            self._step_orders[symbol].clear()
            self._sz_cancels[symbol].clear()
            self._step_trades[symbol].clear()

        self._last_minute[symbol] = minute

    # ── Helpers ────────────────────────────────────────────────────────────────

    @staticmethod
    def _prune(buf: deque, now: datetime) -> None:
        """Remove events older than _BUFFER_MAX_SEC."""
        cutoff = now - timedelta(seconds=_BUFFER_MAX_SEC)
        while buf and buf[0]['ts'] < cutoff:
            buf.popleft()

    def _parse_ts(self, symbol: str, tick_data: dict) -> Optional[datetime]:
        """Parse data_time (hhmmssmmm int) to datetime using the backtest trading date."""
        try:
            dt_int = int(tick_data.get('data_time', 0))
            if dt_int <= 0:
                return None
            hh = dt_int // 10_000_000
            mm = (dt_int // 100_000) % 100
            ss = (dt_int // 1_000) % 100
            ms = dt_int % 1_000
            return self._trading_date.replace(hour=hh, minute=mm, second=ss,
                                              microsecond=ms * 1000)
        except Exception:
            return None

    @staticmethod
    def _parse_side(tick_data: dict) -> int:
        """
        Determine order side: 1=buy, -1=sell, 0=unknown.
        Checks 'side', 'order_side', 'bid_no', 'bs_flag' fields.
        """
        side_raw = tick_data.get('side', tick_data.get('order_side', None))
        if side_raw is not None:
            s = int(side_raw)
            if s == 1:
                return 1
            if s in (-1, 2):
                return -1

        # SZ: bid_no != 0 → buy
        bid_no = tick_data.get('bid_no', None)
        if bid_no is not None:
            return 1 if int(bid_no) != 0 else -1

        # SH: bs_flag or trade_flag
        bs_raw = tick_data.get('bs_flag', tick_data.get('trade_flag', None))
        if bs_raw is not None:
            if isinstance(bs_raw, bytes):
                ch = chr(bs_raw[0]) if bs_raw else 'N'
            else:
                ch = chr(int(bs_raw)) if isinstance(bs_raw, int) else str(bs_raw).strip()
            if ch in ('B', 'b'):
                return 1
            if ch in ('S', 's'):
                return -1

        return 0

    @staticmethod
    def _parse_direction(symbol: str, tick_data: dict) -> int:
        """Parse trade direction from tick_data: 1=buy, -1=sell, 0=unknown."""
        if symbol.startswith('SH.'):
            bs_raw = tick_data.get('trade_flag', 78)
            if isinstance(bs_raw, bytes):
                ch = chr(bs_raw[0]) if bs_raw else 'N'
            else:
                ch = chr(int(bs_raw)) if isinstance(bs_raw, int) else str(bs_raw).strip()
            if ch == 'B':
                return 1
            elif ch == 'S':
                return -1
            return 0
        elif symbol.startswith('SZ.'):
            bid_no = int(tick_data.get('bid_no', 0))
            return 1 if bid_no != 0 else -1
        return 0
