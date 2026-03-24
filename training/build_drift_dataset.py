"""
Build Drift training dataset: one row per 3-second decision point
within parent order execution windows.

Usage:
    python training/build_drift_dataset.py --date 20251219

Output: training/datasets/drift_dataset_{date}.parquet
Schema: data-model.md §4
"""

import sys
import os
import argparse
import yaml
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
HDB_DIR                = "D:/hdb_data"
_DECISION_INTERVAL_SEC = 3
_DRIFT_WINDOW_SEC      = 10
_MIN_TICK_COVERAGE     = 2
_LUNCH_START_SEC       = 11 * 3600 + 30 * 60   # 11:30:00
_LUNCH_END_SEC         = 13 * 3600              # 13:00:00
_AUG_CONS              = 10000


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
    """
    db = DB(HDB_DIR)
    hdb_file = db.open_file(f"marketdata/tick_{date_str}", mode="r")
    tick_times = tick_data = trade_times = trade_data = None
    try:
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
            print(f"  [WARN] SecurityTick failed for {symbol}: {e}")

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
            print(f"  [WARN] StepTrade failed for {symbol}: {e}")
    finally:
        try:
            hdb_file.close()
        except Exception:
            pass

    return tick_times, tick_data, trade_times, trade_data


def _tick_snap_at_sec(tick_times: np.ndarray, tick_data, t_sec: float) -> dict | None:
    """Get tick snapshot dict at or just before t_sec. Prices are raw ×10000."""
    if tick_times is None or len(tick_times) == 0:
        return None
    idx = int(np.searchsorted(tick_times, t_sec, side='right')) - 1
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


def _mid_at_sec(tick_times: np.ndarray, tick_data, t_sec: float) -> float | None:
    """Get mid price (yuan) at or just before t_sec from SecurityTick bid1/ask1."""
    snap = _tick_snap_at_sec(tick_times, tick_data, t_sec)
    if snap is None:
        return None
    bid1_raw = float(snap['bid_price'][0]) if snap['bid_price'] else 0
    ask1_raw = float(snap['ask_price'][0]) if snap['ask_price'] else 0
    if bid1_raw <= 0 or ask1_raw <= 0:
        return None
    return (bid1_raw + ask1_raw) / 2.0 / _AUG_CONS


def _tick_coverage_count(tick_times: np.ndarray, t0_sec: float, t1_sec: float) -> int:
    """Count SecurityTick records in [t0_sec, t1_sec]."""
    if tick_times is None or len(tick_times) == 0:
        return 0
    lo = int(np.searchsorted(tick_times, t0_sec, side='left'))
    hi = int(np.searchsorted(tick_times, t1_sec, side='right'))
    return hi - lo


def _crosses_lunch(t0_sec: float, t1_sec: float) -> bool:
    """True if [t0_sec, t1_sec] crosses lunch break 11:30–13:00."""
    return t0_sec < _LUNCH_END_SEC and t1_sec > _LUNCH_START_SEC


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

def _load_parent_orders(date: str) -> list:
    candidates = [
        os.path.join(_BASE, 'results', 'v1.0', f'parent_orders_{date}.yaml'),
        os.path.join(_BASE, 'config', f'parent_orders_{date}.yaml'),
        os.path.join(_BASE, '..', 'optimal_execution', 'config',
                     f'parent_orders_{date}.yaml'),
    ]
    for path in candidates:
        if os.path.exists(path):
            with open(path, encoding='utf-8') as f:
                data = yaml.safe_load(f)
            return data.get('parent_orders', [])
    raise FileNotFoundError(
        f"Parent orders not found for {date}. Tried: {candidates}")


def build_drift_dataset(date: str) -> pd.DataFrame:
    print(f"[DriftDataset] Building for {date} ...")

    parent_orders = _load_parent_orders(date)
    trading_date  = datetime.strptime(date, '%Y%m%d')
    market_close_sec  = 15 * 3600
    hard_deadline_sec = 14 * 3600 + 57 * 60   # 14:57:00

    sb = StateBuilder()
    rows = []
    dropped = 0

    # Group by symbol to load HDB data once per symbol
    by_symbol: dict[str, list] = {}
    for raw in parent_orders:
        by_symbol.setdefault(raw['symbol'], []).append(raw)

    for symbol, sym_orders in by_symbol.items():
        print(f"  Processing {symbol} ({len(sym_orders)} orders)...")
        tick_times, tick_data, trade_times, trade_data = _load_symbol_data(date, symbol)
        if tick_times is None:
            print(f"  [WARN] No tick data for {symbol} — skipping")
            continue

        for raw in sym_orders:
            side = int(raw['side'])
            tv   = int(raw['total_volume'])
            st   = datetime.strptime(f"{date} {raw['start_time']}", '%Y%m%d %H:%M:%S')
            et   = datetime.strptime(f"{date} {raw['end_time']}",   '%Y%m%d %H:%M:%S')
            oid  = raw.get('order_id', f"{symbol}_{side}_{raw['start_time']}")

            st_sec = datetime_to_sec(st)
            et_sec = min(datetime_to_sec(et), hard_deadline_sec)

            class _FakePO:
                def __init__(self, sym, sd, tv_, st_, et_, oid_):
                    self.symbol        = sym
                    self.side          = sd
                    self.total_volume  = tv_
                    self.filled_volume = 0
                    self.start_time    = st_
                    self.end_time      = et_
                    self.order_id      = oid_
                    self.is_complete   = False
                def elapsed_trading_seconds(self, now):
                    return max(0.0, (now - self.start_time).total_seconds())
                def trading_seconds(self):
                    return max(1.0, (self.end_time - self.start_time).total_seconds())
                def lot_size(self): return 100
                def remaining_volume(self): return max(0, self.total_volume - self.filled_volume)
                def is_in_window(self, now): return self.start_time <= now <= self.end_time

            fake_po = _FakePO(symbol, side, tv, st, et, oid)

            t0_sec = st_sec
            while t0_sec < et_sec:
                t1_sec = t0_sec + _DRIFT_WINDOW_SEC

                # Exclusion: t0+10s exceeds deadline or market close
                if t1_sec > et_sec or t1_sec > market_close_sec:
                    t0_sec += _DECISION_INTERVAL_SEC
                    dropped += 1
                    continue

                # Exclusion: crosses lunch break
                if _crosses_lunch(t0_sec, t1_sec):
                    t0_sec += _DECISION_INTERVAL_SEC
                    dropped += 1
                    continue

                # Exclusion: insufficient tick coverage in [t0, t1]
                if _tick_coverage_count(tick_times, t0_sec, t1_sec) < _MIN_TICK_COVERAGE:
                    t0_sec += _DECISION_INTERVAL_SEC
                    dropped += 1
                    continue

                tick_snap = _tick_snap_at_sec(tick_times, tick_data, t0_sec)
                if tick_snap is None:
                    t0_sec += _DECISION_INTERVAL_SEC
                    dropped += 1
                    continue

                t0_dt = sec_to_datetime(t0_sec, trading_date)
                recent = _recent_trades_before_sec(
                    trade_times, trade_data, symbol, t0_sec, 30.0, trading_date)

                state = sb.build(fake_po, t0_dt, {symbol: tick_snap}, 0, recent, trading_date)
                if state is None:
                    t0_sec += _DECISION_INTERVAL_SEC
                    dropped += 1
                    continue

                # Drift label: signed_drift_10s_bp = side_sign * (mid_t1 - mid_t0) / mid_t0 * 10000
                mid_t0 = _mid_at_sec(tick_times, tick_data, t0_sec)
                mid_t1 = _mid_at_sec(tick_times, tick_data, t1_sec)
                if mid_t0 is None or mid_t1 is None or mid_t0 <= 0:
                    t0_sec += _DECISION_INTERVAL_SEC
                    dropped += 1
                    continue

                side_sign   = 1.0 if side == 1 else -1.0
                signed_drift = side_sign * (mid_t1 - mid_t0) / mid_t0 * 10000.0

                record = {
                    'trade_date':      date,
                    'symbol':          symbol,
                    'parent_order_id': oid,
                    'decision_time':   t0_dt,
                }
                record.update(state)
                record.update({
                    'mid_t0':              float(mid_t0),
                    'mid_t10':             float(mid_t1),
                    'signed_drift_10s_bp': float(signed_drift),
                })
                rows.append(record)

                t0_sec += _DECISION_INTERVAL_SEC

    df = pd.DataFrame(rows)
    total_possible = len(rows) + dropped
    drop_rate = dropped / max(total_possible, 1)
    print(f"  Rows produced: {len(df)}, dropped: {dropped} ({drop_rate:.1%})")
    if drop_rate > 0.10:
        raise ValueError(f"Drop rate {drop_rate:.1%} exceeds 10% threshold — check data quality")

    return df


def _validate(df: pd.DataFrame) -> None:
    assert 'signed_drift_10s_bp' in df.columns, "Missing signed_drift_10s_bp"
    variance = df['signed_drift_10s_bp'].var()
    print(f"  signed_drift_10s_bp: mean={df['signed_drift_10s_bp'].mean():.3f} "
          f"std={df['signed_drift_10s_bp'].std():.3f} var={variance:.4f}")
    if variance < 1e-6:
        print("  [WARN] signed_drift_10s_bp has near-zero variance — check data")

    null_counts = df.isnull().sum()
    null_cols = null_counts[null_counts > 0]
    if not null_cols.empty:
        print(f"  [WARN] Null columns:\n{null_cols}")


def main():
    parser = argparse.ArgumentParser(description='Build drift training dataset')
    parser.add_argument('--date', required=True, help='Trading date YYYYMMDD')
    args = parser.parse_args()

    df = build_drift_dataset(args.date)
    _validate(df)

    out_dir = os.path.join(_BASE, 'training', 'datasets')
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, f'drift_dataset_{args.date}.parquet')
    df.to_parquet(out_path, index=False)
    print(f"[DriftDataset] Written to {out_path}")


if __name__ == '__main__':
    main()
