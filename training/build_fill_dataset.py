"""
Build Fill training dataset from real child orders.

Usage:
    python training/build_fill_dataset.py --date 20251219

Output: training/datasets/fill_dataset_{date}.parquet
Schema: data-model.md §3
"""

import sys
import os
import argparse
from datetime import datetime, timedelta

import numpy as np
import pandas as pd

# ── Path setup ────────────────────────────────────────────────────────────────
_BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _BASE)

# DLL bootstrap — reuse optimal_execution venv (same pattern as generate_parent_orders.py)
_venv_dir = os.path.abspath(os.path.join(_BASE, '..', 'optimal_execution', '.venv'))
_dll_path = os.path.join(_venv_dir, 'Lib', 'site-packages', 'hft_py',
                          'hft_c_lib', 'lib', 'release')
if os.path.exists(_dll_path):
    os.add_dll_directory(_dll_path)

from hdb import DB
from features.state_builder import StateBuilder


# ── Constants ─────────────────────────────────────────────────────────────────
HDB_DIR          = "D:/hdb_data"
_FILL_WINDOW_SEC = 5
_TICK_SIZE_YUAN  = 0.01
_STALE_TICK_SEC  = 5
_AUG_CONS        = 10000   # price raw = price_yuan × AUG_CONS


# ── Time helpers ──────────────────────────────────────────────────────────────

def hhmmssmmm_to_sec(t: int) -> float:
    t = int(t)
    hh = t // 10000000
    mm = (t // 100000) % 100
    ss = (t // 1000) % 100
    mmm = t % 1000
    return hh * 3600 + mm * 60 + ss + mmm / 1000.0


def datetime_to_sec(dt: datetime) -> float:
    return dt.hour * 3600 + dt.minute * 60 + dt.second + dt.microsecond / 1e6


def sec_to_datetime(sec: float, trading_date: datetime) -> datetime:
    hh = int(sec // 3600)
    mm = int((sec % 3600) // 60)
    ss = int(sec % 60)
    us = int((sec % 1) * 1_000_000)
    return trading_date.replace(hour=hh, minute=mm, second=ss, microsecond=us)


# ── HDB data loaders ──────────────────────────────────────────────────────────

def _load_symbol_data(date_str: str, symbol: str):
    """
    Load SecurityTick and SH/SZStepTrade from HDB for a symbol+date.
    Returns (tick_times_sec, tick_data, trade_times_sec, trade_data).
    Any of the four can be None if data unavailable.
    """
    db = DB(HDB_DIR)
    hdb_file = db.open_file(f"marketdata/tick_{date_str}", mode="r")
    tick_times = tick_data = trade_times = trade_data = None
    try:
        # SecurityTick
        try:
            task = hdb_file.open_read_task(symbols=[symbol], types=["SecurityTick"])
            items = task.read()
            task.close()
            if items is not None and len(items) > 0:
                td = hdb_file.data_types[items["type_id"][0]].items_data(items["data"])
                if td is not None and len(td) > 0:
                    tick_times = np.array([hhmmssmmm_to_sec(int(t)) for t in td["time"]],
                                          dtype=np.float64)
                    tick_data = td
        except Exception as e:
            print(f"  [WARN] SecurityTick query failed for {symbol}: {e}")

        # StepTrade
        trade_type = "SHStepTrade" if symbol.startswith("SH.") else "SZStepTrade"
        try:
            task = hdb_file.open_read_task(symbols=[symbol], types=[trade_type])
            items = task.read()
            task.close()
            if items is not None and len(items) > 0:
                trd = hdb_file.data_types[items["type_id"][0]].items_data(items["data"])
                if trd is not None and len(trd) > 0:
                    time_field = "trade_time" if symbol.startswith("SH.") else "transact_time"
                    trade_times = np.array([hhmmssmmm_to_sec(int(t)) for t in trd[time_field]],
                                           dtype=np.float64)
                    trade_data = trd
        except Exception as e:
            print(f"  [WARN] StepTrade query failed for {symbol} ({trade_type}): {e}")
    finally:
        try:
            hdb_file.close()
        except Exception:
            pass

    return tick_times, tick_data, trade_times, trade_data


def _tick_snap_at_sec(tick_times: np.ndarray, tick_data, submit_sec: float) -> dict | None:
    """Get tick snapshot dict at or just before submit_sec. Prices are raw ×10000."""
    if tick_times is None or len(tick_times) == 0:
        return None
    idx = int(np.searchsorted(tick_times, submit_sec, side='right')) - 1
    if idx < 0:
        return None
    row = tick_data[idx]
    return {
        'bid_price': row['bid_price'].tolist(),
        'ask_price': row['ask_price'].tolist(),
        'bid_vol':   row['bid_vol'].tolist(),
        'ask_vol':   row['ask_vol'].tolist(),
        'time_sec':  float(tick_times[idx]),
    }


def _fill_qty_in_5s(
    trade_times: np.ndarray,
    trade_data,
    symbol: str,
    submit_sec: float,
    order_price_yuan: float,
    order_qty: int,
    side: int,
) -> int:
    """
    Estimate fill qty within [submit_sec, submit_sec+5s] from StepTrade (FR-004).

    For a buy order at order_price_yuan: count trade volume where
    trade_price <= order_price (i.e. trades that could fill our limit buy).
    For a sell order: count trade volume where trade_price >= order_price.
    Cap at order_qty.
    """
    if trade_times is None or len(trade_times) == 0:
        return 0

    lo = int(np.searchsorted(trade_times, submit_sec, side='left'))
    hi = int(np.searchsorted(trade_times, submit_sec + _FILL_WINDOW_SEC, side='right'))
    if lo >= hi:
        return 0

    order_price_raw = int(round(order_price_yuan * _AUG_CONS))
    is_sh = symbol.startswith("SH.")
    dtype_names = set(trade_data.dtype.names)
    fill_qty = 0

    for i in range(lo, hi):
        row = trade_data[i]
        if is_sh:
            flag = int(row['bs_flag'])
            if flag == 78:   # neutral/cancelled
                continue
            price_raw = int(row['trade_price'])
            qty = int(row['trade_qty'])
        else:
            exec_type = int(row['exec_type'])
            if exec_type == 67:  # cancelled
                continue
            price_raw = int(row['last_px'])
            qty = int(row['last_qty'])

        if side == 1:   # buy: need trades at or below our limit price
            if price_raw <= order_price_raw:
                fill_qty += qty
        else:           # sell: need trades at or above our limit price
            if price_raw >= order_price_raw:
                fill_qty += qty

    return min(fill_qty, order_qty)


def _recent_trades_before_sec(
    trade_times: np.ndarray,
    trade_data,
    symbol: str,
    t_sec: float,
    window_sec: float,
    trading_date: datetime,
) -> list[dict]:
    """Get trades in [t_sec - window_sec, t_sec) as list of dicts for StateBuilder."""
    if trade_times is None or len(trade_times) == 0:
        return []

    start = t_sec - window_sec
    lo = int(np.searchsorted(trade_times, start, side='left'))
    hi = int(np.searchsorted(trade_times, t_sec, side='left'))
    if lo >= hi:
        return []

    is_sh = symbol.startswith("SH.")
    dtype_names = set(trade_data.dtype.names)
    result = []

    for i in range(lo, hi):
        row = trade_data[i]
        if is_sh:
            price  = float(row['trade_price']) / _AUG_CONS
            volume = int(row['trade_qty'])
            flag   = int(row['bs_flag'])
            direction = 1 if flag == 66 else (-1 if flag == 83 else 0)
        else:
            if int(row['exec_type']) == 67:
                continue
            price  = float(row['last_px']) / _AUG_CONS
            volume = int(row['last_qty'])
            offer_seq = int(row['offer_appl_seq_num']) if 'offer_appl_seq_num' in dtype_names else -1
            bid_seq   = int(row['bid_appl_seq_num'])   if 'bid_appl_seq_num'   in dtype_names else -1
            if offer_seq == 0:
                direction = 1
            elif bid_seq == 0:
                direction = -1
            else:
                direction = 0

        trade_dt = sec_to_datetime(float(trade_times[i]), trading_date)
        result.append({'trade_time': trade_dt, 'price': price,
                       'volume': volume, 'direction': direction})
    return result


# ── Dataset builder ───────────────────────────────────────────────────────────

def _load_child_orders(date: str) -> pd.DataFrame:
    path = os.path.join(_BASE, 'results', 'v1.0', f'child_orders_{date}.parquet')
    if not os.path.exists(path):
        raise FileNotFoundError(f"Child orders not found: {path}")
    return pd.read_parquet(path)


def build_fill_dataset(date: str) -> pd.DataFrame:
    print(f"[FillDataset] Building for {date} ...")

    child_orders = _load_child_orders(date)
    print(f"  Loaded {len(child_orders)} child orders")

    if not pd.api.types.is_datetime64_any_dtype(child_orders['submit_time']):
        child_orders['submit_time'] = pd.to_datetime(child_orders['submit_time'])

    trading_date = datetime.strptime(date, '%Y%m%d')
    sb = StateBuilder()
    rows = []
    dropped = 0

    symbols = child_orders['symbol'].unique()
    for symbol in symbols:
        print(f"  Processing {symbol} ...")
        sym_orders = child_orders[child_orders['symbol'] == symbol].copy()

        tick_times, tick_data, trade_times, trade_data = _load_symbol_data(date, symbol)
        if tick_times is None:
            print(f"  [WARN] No tick data for {symbol} — skipping")
            dropped += len(sym_orders)
            continue

        for _, row in sym_orders.iterrows():
            submit_time = pd.Timestamp(row['submit_time']).to_pydatetime()
            order_qty   = int(row['volume'])
            order_price = float(row['price'])   # yuan (price_int / aug_cons from parquet)
            side        = int(row['side'])
            cl_id       = str(row['cl_id'])
            parent_id   = str(row['parent_order_id'])

            if order_qty <= 0:
                dropped += 1
                continue

            submit_sec = datetime_to_sec(submit_time)

            tick_snap = _tick_snap_at_sec(tick_times, tick_data, submit_sec)
            if tick_snap is None:
                dropped += 1
                continue

            stale = submit_sec - tick_snap['time_sec']
            if stale > _STALE_TICK_SEC:
                dropped += 1
                continue

            # bid1/ask1 in yuan (StateBuilder expects raw ×10000, but local comparisons use yuan)
            bid1_raw = float(tick_snap['bid_price'][0]) if tick_snap['bid_price'] else 0
            ask1_raw = float(tick_snap['ask_price'][0]) if tick_snap['ask_price'] else 0
            bid1 = bid1_raw / _AUG_CONS
            ask1 = ask1_raw / _AUG_CONS

            if bid1 <= 0 or ask1 <= 0 or ask1 <= bid1:
                dropped += 1
                continue

            recent = _recent_trades_before_sec(
                trade_times, trade_data, symbol, submit_sec, 30.0, trading_date)

            class _FakePO:
                def __init__(self, sym, sd, tv, fv, st, et):
                    self.symbol        = sym
                    self.side          = sd
                    self.total_volume  = tv
                    self.filled_volume = fv
                    self.start_time    = st
                    self.end_time      = et
                    self.is_complete   = False
                def elapsed_trading_seconds(self, now):
                    return max(0.0, (now - self.start_time).total_seconds())
                def trading_seconds(self):
                    return max(1.0, (self.end_time - self.start_time).total_seconds())
                def lot_size(self): return 100
                def remaining_volume(self): return max(0, self.total_volume - self.filled_volume)
                def is_in_window(self, now): return self.start_time <= now <= self.end_time

            fake_po = _FakePO(
                sym=symbol, sd=side,
                tv=order_qty * 10, fv=0,
                st=submit_time - timedelta(minutes=30),
                et=submit_time + timedelta(minutes=30),
            )

            # StateBuilder receives raw ×10000 prices in tick_snap (no pre-division)
            state = sb.build(fake_po, submit_time, {symbol: tick_snap}, 0, recent, trading_date)
            if state is None:
                dropped += 1
                continue

            # Fill labels via StepTrade (FR-004)
            fill_qty_5s   = _fill_qty_in_5s(
                trade_times, trade_data, symbol, submit_sec,
                order_price, order_qty, side)
            fill_prob_5s  = int(fill_qty_5s > 0)
            fill_ratio_5s = min(1.0, fill_qty_5s / max(order_qty, 1))

            # Action type inferred from price vs bid1/ask1
            if side == 1:  # buy
                if order_price <= bid1:
                    action_type = 'PASSIVE_BEST'
                elif order_price < ask1:
                    action_type = 'PASSIVE_IMPROVE'
                elif abs(order_price - ask1) < 1e-6:
                    action_type = 'AGGRESSIVE_CROSS'
                else:
                    action_type = 'AGGRESSIVE_PLUS'
                is_aggressive = int(order_price >= ask1)
            else:          # sell
                if order_price >= ask1:
                    action_type = 'PASSIVE_BEST'
                elif order_price > bid1:
                    action_type = 'PASSIVE_IMPROVE'
                elif abs(order_price - bid1) < 1e-6:
                    action_type = 'AGGRESSIVE_CROSS'
                else:
                    action_type = 'AGGRESSIVE_PLUS'
                is_aggressive = int(order_price <= bid1)

            price_minus_bid1_ticks = (order_price - bid1) / _TICK_SIZE_YUAN
            price_minus_ask1_ticks = (order_price - ask1) / _TICK_SIZE_YUAN

            record = {
                'trade_date':      date,
                'symbol':          symbol,
                'parent_order_id': parent_id,
                'child_order_id':  cl_id,
            }
            record.update(state)
            record.update({
                'action_type':            action_type,
                'order_price':            float(order_price),
                'order_qty':              int(order_qty),
                'price_minus_bid1_ticks': float(price_minus_bid1_ticks),
                'price_minus_ask1_ticks': float(price_minus_ask1_ticks),
                'wait_horizon_sec':       _FILL_WINDOW_SEC,
                'fill_qty_5s':            int(fill_qty_5s),
                'fill_prob_5s':           int(fill_prob_5s),
                'fill_ratio_5s':          float(fill_ratio_5s),
                'is_aggressive':          int(is_aggressive),
            })
            rows.append(record)

    df = pd.DataFrame(rows)
    drop_rate = dropped / max(len(child_orders), 1)
    print(f"  Rows produced: {len(df)}, dropped: {dropped} ({drop_rate:.1%})")
    if drop_rate > 0.10:
        raise ValueError(f"Drop rate {drop_rate:.1%} exceeds 10% threshold — check data quality")

    return df


def _validate(df: pd.DataFrame) -> None:
    assert 'fill_prob_5s' in df.columns and df['fill_prob_5s'].isin([0, 1]).all(), \
        "fill_prob_5s must be binary {0, 1}"
    assert (df['fill_ratio_5s'] >= 0).all() and (df['fill_ratio_5s'] <= 1).all(), \
        "fill_ratio_5s must be in [0, 1]"

    print(f"  fill_prob_5s distribution: {df['fill_prob_5s'].value_counts().to_dict()}")
    print(f"  fill_ratio_5s: mean={df['fill_ratio_5s'].mean():.3f} "
          f"std={df['fill_ratio_5s'].std():.3f}")

    null_counts = df.isnull().sum()
    null_cols = null_counts[null_counts > 0]
    if not null_cols.empty:
        print(f"  [WARN] Null columns:\n{null_cols}")


def main():
    parser = argparse.ArgumentParser(description='Build fill training dataset')
    parser.add_argument('--date', required=True, help='Trading date YYYYMMDD')
    args = parser.parse_args()

    df = build_fill_dataset(args.date)
    _validate(df)

    out_dir = os.path.join(_BASE, 'training', 'datasets')
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, f'fill_dataset_{args.date}.parquet')
    df.to_parquet(out_path, index=False)
    print(f"[FillDataset] Written to {out_path}")


if __name__ == '__main__':
    main()
