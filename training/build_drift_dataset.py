"""
Build Drift training dataset: one row per 3-second decision point
within parent order execution windows.

Usage:
    python training/build_drift_dataset.py --date 20251219

Output: training/datasets/drift_dataset_{date}.parquet
Schema: data-model.md §4

Performance notes (see .doc/dataset_builder_refactor_plan_20260325.md):
  - _DriftFakePO defined at module level (not inside hot loop)
  - Decision time grid generated with np.arange; filters applied as numpy masks
  - bid1/ask1 pre-extracted from tick_data as full column arrays for vectorised mid
  - Trade list-of-dicts pre-built once per symbol; inner loop only slices
  - signed_drift_10s_bp label computed in one numpy expression
  - Single-date builds support symbol-level parallelism via --workers
"""

from __future__ import annotations
import sys
import os
import argparse
import yaml
import gc
from datetime import datetime, timedelta
from typing import Optional, List

import numpy as np
import pandas as pd

# ── Path setup ────────────────────────────────────────────────────────────────
_BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _BASE)

# DLL bootstrap — reuse optimal_execution venv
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


# ── Module-level FakePO ───────────────────────────────────────────────────────

class _DriftFakePO:
    """Mimics ParentOrder interface with lunch-break-aware time methods."""
    __slots__ = ('symbol', 'side', 'total_volume', 'filled_volume',
                 'start_time', 'end_time', 'order_id', 'is_complete',
                 '_morning_end', '_afternoon_start')

    def __init__(self, sym, sd, tv_, st_, et_, oid_):
        self.symbol        = sym
        self.side          = sd
        self.total_volume  = tv_
        self.filled_volume = 0
        self.start_time    = st_
        self.end_time      = et_
        self.order_id      = oid_
        self.is_complete   = False
        self._morning_end      = st_.replace(hour=11, minute=30, second=0, microsecond=0)
        self._afternoon_start  = st_.replace(hour=13, minute=0,  second=0, microsecond=0)

    def trading_seconds(self):
        """Exclude lunch break — mirrors ParentOrder.trading_seconds()."""
        total = (self.end_time - self.start_time).total_seconds()
        if self.start_time < self._morning_end and self.end_time > self._afternoon_start:
            total -= (self._afternoon_start - self._morning_end).total_seconds()
        return max(int(total), 1)

    def elapsed_trading_seconds(self, now):
        """Exclude lunch break — mirrors ParentOrder.elapsed_trading_seconds()."""
        if now <= self.start_time:
            return 0
        if now >= self.end_time:
            return self.trading_seconds()
        elapsed = (now - self.start_time).total_seconds()
        if self.start_time < self._morning_end and now > self._afternoon_start:
            lo = max(self.start_time, self._morning_end)
            hi = min(now, self._afternoon_start)
            if hi > lo:
                elapsed -= (hi - lo).total_seconds()
        return max(int(elapsed), 0)

    def lot_size(self):
        return 200 if self.symbol.startswith('SH.688') else 100

    def remaining_volume(self): return max(0, self.total_volume - self.filled_volume)
    def is_in_window(self, now): return self.start_time <= now <= self.end_time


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
    Returns (tick_times_sec, tick_data, trade_times_sec, trade_data, db, hdb_file).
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
    except Exception:
        try:
            hdb_file.close()
        except Exception:
            pass
        raise

    return tick_times, tick_data, trade_times, trade_data, db, hdb_file


def _tick_snap_by_idx(tick_data, idx: int, time_sec: float) -> dict:
    """Build tick snapshot dict from a precomputed tick_data index."""
    row = tick_data[idx]
    return {
        'bid_price': row['bid_price'].tolist(),
        'ask_price': row['ask_price'].tolist(),
        'bid_vol':   row['bid_vol'].tolist(),
        'ask_vol':   row['ask_vol'].tolist(),
        'time_sec':  time_sec,
    }


def _build_trade_list(
    trade_times: np.ndarray,
    trade_data,
    symbol: str,
    trading_date: datetime,
):
    """
    Pre-convert all valid trade rows to list of dicts for StateBuilder.
    Done once per symbol; inner loops just slice by index.

    Returns (filtered_times: np.ndarray, trades_list: list[dict]).
    Filtered times exclude SZ cancelled trades (exec_type=67).
    """
    if trade_times is None or len(trade_times) == 0:
        return np.empty(0, dtype=np.float64), []

    is_sh = symbol.startswith("SH.")
    dtype_names = set(trade_data.dtype.names)
    result_times: List[float] = []
    result: List[dict] = []

    for i in range(len(trade_times)):
        row   = trade_data[i]
        t_sec = float(trade_times[i])

        if is_sh:
            price     = float(row['trade_price']) / _AUG_CONS
            volume    = int(row['trade_qty'])
            flag      = int(row['bs_flag'])
            direction = 1 if flag == 66 else (-1 if flag == 83 else 0)
        else:
            if int(row['exec_type']) == 67:
                continue   # skip cancelled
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

        result_times.append(t_sec)
        result.append({
            'trade_time': sec_to_datetime(t_sec, trading_date),
            'price':      price,
            'volume':     volume,
            'direction':  direction,
        })

    return np.array(result_times, dtype=np.float64), result


def _recent_from_list(
    filtered_times: np.ndarray,
    trades_list: list,
    t_sec: float,
    window_sec: float,
) -> list:
    """Slice pre-built trade list for window [t_sec - window_sec, t_sec)."""
    if len(filtered_times) == 0:
        return []
    lo = int(np.searchsorted(filtered_times, t_sec - window_sec, side='left'))
    hi = int(np.searchsorted(filtered_times, t_sec,              side='left'))
    return trades_list[lo:hi]


def _extract_bid1_ask1_arrays(tick_data) -> tuple:
    """
    Pre-extract first-level bid/ask price arrays for entire tick_data.
    Returns (bid1_all, ask1_all) as float64 arrays in yuan (divided by AUG_CONS).
    Uses vectorised column indexing when tick_data['bid_price'] is 2-D.
    """
    try:
        bp = tick_data['bid_price']
        ap = tick_data['ask_price']
        if bp.ndim == 2:
            bid1_all = bp[:, 0].astype(np.float64) / _AUG_CONS
            ask1_all = ap[:, 0].astype(np.float64) / _AUG_CONS
        else:
            # 1-D fallback (single level)
            bid1_all = bp.astype(np.float64) / _AUG_CONS
            ask1_all = ap.astype(np.float64) / _AUG_CONS
    except Exception:
        # Element-by-element fallback
        n = len(tick_data)
        bid1_all = np.zeros(n, dtype=np.float64)
        ask1_all = np.zeros(n, dtype=np.float64)
        for k in range(n):
            row = tick_data[k]
            bp_row = row['bid_price']
            ap_row = row['ask_price']
            if len(bp_row) > 0:
                bid1_all[k] = float(bp_row[0]) / _AUG_CONS
            if len(ap_row) > 0:
                ask1_all[k] = float(ap_row[0]) / _AUG_CONS
    return bid1_all, ask1_all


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


def _build_symbol_drift(
    date: str,
    symbol: str,
    sym_orders: list,
    trading_date: datetime,
) -> tuple:
    """
    Build drift dataset rows for one symbol.
    Returns (rows: list[dict], drop_counts: dict).
    Top-level function so it is picklable for ProcessPoolExecutor.
    """
    market_close_sec  = 15 * 3600
    hard_deadline_sec = 14 * 3600 + 57 * 60   # 14:57:00

    tick_times, tick_data, trade_times, trade_data, db, hdb_file = \
        _load_symbol_data(date, symbol)

    if tick_times is None:
        print(f"  [WARN] No tick data for {symbol} — skipping")
        try:
            hdb_file.close()
        except Exception:
            pass
        return [], {'no_tick': len(sym_orders)}

    # Pre-build trade list and bid1/ask1 column arrays once per symbol
    filtered_trade_times, all_trades = _build_trade_list(
        trade_times, trade_data, symbol, trading_date)
    tick_bid1_all, tick_ask1_all = _extract_bid1_ask1_arrays(tick_data)

    sb = StateBuilder()
    rows: List[dict] = []
    drop_counts = {
        'deadline': 0, 'lunch': 0, 'coverage': 0,
        'tick_snap': 0, 'mid': 0, 'state': 0,
    }

    for raw in sym_orders:
        side = int(raw['side'])
        tv   = int(raw['total_volume'])
        st   = datetime.strptime(f"{date} {raw['start_time']}", '%Y%m%d %H:%M:%S')
        et   = datetime.strptime(f"{date} {raw['end_time']}",   '%Y%m%d %H:%M:%S')
        oid  = raw.get('order_id', f"{symbol}_{side}_{raw['start_time']}")

        st_sec = datetime_to_sec(st)
        et_sec = min(datetime_to_sec(et), hard_deadline_sec)

        fake_po  = _DriftFakePO(symbol, side, tv, st, et, oid)
        total_ts = fake_po.trading_seconds()
        lot      = fake_po.lot_size()
        side_sign = 1.0 if side == 1 else -1.0

        # ── Phase 3: vectorised time grid ─────────────────────────────────────

        # 1. Generate ALL candidate t0 points in one shot
        t0_all = np.arange(st_sec, et_sec, _DECISION_INTERVAL_SEC)
        if len(t0_all) == 0:
            continue
        t1_all = t0_all + _DRIFT_WINDOW_SEC

        # 2. Filter — deadline / market close (sequential to match original drop semantics)
        mask = (t1_all <= et_sec) & (t1_all <= market_close_sec)
        drop_counts['deadline'] += int((~mask).sum())
        t0_f = t0_all[mask];  t1_f = t1_all[mask]
        if len(t0_f) == 0:
            continue

        # 3. Filter — crosses lunch break
        lunch_mask = ~((t0_f < _LUNCH_END_SEC) & (t1_f > _LUNCH_START_SEC))
        drop_counts['lunch'] += int((~lunch_mask).sum())
        t0_f = t0_f[lunch_mask];  t1_f = t1_f[lunch_mask]
        if len(t0_f) == 0:
            continue

        # 4. Filter — insufficient tick coverage
        lo_cov = np.searchsorted(tick_times, t0_f, side='left')
        hi_cov = np.searchsorted(tick_times, t1_f, side='right')
        cov_mask = (hi_cov - lo_cov) >= _MIN_TICK_COVERAGE
        drop_counts['coverage'] += int((~cov_mask).sum())
        t0_f = t0_f[cov_mask];  t1_f = t1_f[cov_mask]
        if len(t0_f) == 0:
            continue

        # 5. Filter — tick snap valid (must have a tick at or before t0)
        snap_idx = np.searchsorted(tick_times, t0_f, side='right') - 1
        snap_valid = snap_idx >= 0
        drop_counts['tick_snap'] += int((~snap_valid).sum())
        t0_f      = t0_f[snap_valid]
        t1_f      = t1_f[snap_valid]
        snap_idx  = snap_idx[snap_valid]
        if len(t0_f) == 0:
            continue

        # 6. Vectorised mid prices — index into pre-extracted arrays
        # Clamp to 0 before indexing (guard against -1; masked out above)
        safe_snap = np.maximum(snap_idx, 0)
        bid1_t0 = tick_bid1_all[safe_snap]
        ask1_t0 = tick_ask1_all[safe_snap]

        t1_snap_idx = np.searchsorted(tick_times, t1_f, side='right') - 1
        valid_t1_snap = t1_snap_idx >= 0
        t1_snap_idx_safe = np.maximum(t1_snap_idx, 0)
        bid1_t1 = tick_bid1_all[t1_snap_idx_safe]
        ask1_t1 = tick_ask1_all[t1_snap_idx_safe]

        mid_valid = (
            valid_t1_snap &
            (bid1_t0 > 0) & (ask1_t0 > 0) &
            (bid1_t1 > 0) & (ask1_t1 > 0)
        )
        drop_counts['mid'] += int((~mid_valid).sum())
        t0_f     = t0_f[mid_valid]
        t1_f     = t1_f[mid_valid]   # noqa — kept for future label extensions
        snap_idx = snap_idx[mid_valid]
        bid1_t0  = bid1_t0[mid_valid]
        ask1_t0  = ask1_t0[mid_valid]
        bid1_t1  = bid1_t1[mid_valid]
        ask1_t1  = ask1_t1[mid_valid]
        if len(t0_f) == 0:
            continue

        mid_t0_arr = (bid1_t0 + ask1_t0) / 2.0
        mid_t1_arr = (bid1_t1 + ask1_t1) / 2.0

        # 7. Batch label computation — pure numpy
        signed_drift_arr = side_sign * (mid_t1_arr - mid_t0_arr) / np.maximum(mid_t0_arr, 1e-8) * 10000.0

        # ── Serial remainder: StateBuilder call per valid point ────────────────
        for j in range(len(t0_f)):
            t0_sec = float(t0_f[j])
            t0_dt  = sec_to_datetime(t0_sec, trading_date)

            # Update filled_volume estimate for this decision point
            elapsed = fake_po.elapsed_trading_seconds(t0_dt)
            fill_ratio = min(1.0, elapsed / max(total_ts, 1))
            fake_po.filled_volume = (int(fill_ratio * tv) // lot) * lot

            tick_snap = _tick_snap_by_idx(
                tick_data, int(snap_idx[j]), float(tick_times[int(snap_idx[j])]))

            # Fast slice from pre-built trade list — no per-point re-iteration
            recent = _recent_from_list(filtered_trade_times, all_trades, t0_sec, 30.0)

            state = sb.build(fake_po, t0_dt, {symbol: tick_snap}, 0, recent, trading_date)
            if state is None:
                drop_counts['state'] += 1
                continue

            record = {
                'trade_date':      date,
                'symbol':          symbol,
                'parent_order_id': oid,
                'decision_time':   t0_dt,
            }
            record.update(state)
            record.update({
                'mid_t0':              float(mid_t0_arr[j]),
                'mid_t10':             float(mid_t1_arr[j]),
                'signed_drift_10s_bp': float(signed_drift_arr[j]),
            })
            rows.append(record)

    # Cleanup
    try:
        hdb_file.close()
    except Exception:
        pass
    del tick_times, tick_data, trade_times, trade_data
    del filtered_trade_times, all_trades, tick_bid1_all, tick_ask1_all
    gc.collect()

    return rows, drop_counts


def build_drift_dataset(date: str, workers: int = 1) -> pd.DataFrame:
    print(f"[DriftDataset] Building for {date} ...")

    parent_orders = _load_parent_orders(date)
    trading_date  = datetime.strptime(date, '%Y%m%d')

    # Group by symbol
    by_symbol: dict = {}
    for raw in parent_orders:
        by_symbol.setdefault(raw['symbol'], []).append(raw)

    sym_args = [
        (date, symbol, orders, trading_date)
        for symbol, orders in by_symbol.items()
    ]

    all_rows: List[dict] = []
    total_dc: dict = {
        'deadline': 0, 'lunch': 0, 'coverage': 0,
        'tick_snap': 0, 'mid': 0, 'state': 0, 'no_tick': 0,
    }

    if workers > 1 and len(sym_args) > 1:
        import concurrent.futures
        print(f"  Building {len(sym_args)} symbols with {workers} workers...")
        with concurrent.futures.ProcessPoolExecutor(max_workers=workers) as ex:
            futures = {ex.submit(_build_symbol_drift, *args): args[1] for args in sym_args}
            for fut in concurrent.futures.as_completed(futures):
                sym = futures[fut]
                try:
                    sym_rows, dc = fut.result()
                    all_rows.extend(sym_rows)
                    for k, v in dc.items():
                        total_dc[k] = total_dc.get(k, 0) + v
                    print(f"    {sym}: {len(sym_rows)} rows")
                except Exception as e:
                    print(f"  [ERROR] {sym} failed: {e}")
    else:
        for args in sym_args:
            symbol = args[1]
            print(f"  Processing {symbol} ({len(args[2])} orders)...")
            sym_rows, dc = _build_symbol_drift(*args)
            all_rows.extend(sym_rows)
            for k, v in dc.items():
                total_dc[k] = total_dc.get(k, 0) + v

    df = pd.DataFrame(all_rows)
    dropped      = sum(total_dc.values())
    total_possible = len(all_rows) + dropped
    drop_rate    = dropped / max(total_possible, 1)

    print(f"  Rows produced: {len(df)}, dropped: {dropped} ({drop_rate:.1%})")
    print(f"    - dropped_deadline:  {total_dc['deadline']}  ({total_dc['deadline']/max(total_possible,1):.1%})")
    print(f"    - dropped_lunch:     {total_dc['lunch']}  ({total_dc['lunch']/max(total_possible,1):.1%})")
    print(f"    - dropped_coverage:  {total_dc['coverage']}  ({total_dc['coverage']/max(total_possible,1):.1%})")
    print(f"    - dropped_tick_snap: {total_dc['tick_snap']}  ({total_dc['tick_snap']/max(total_possible,1):.1%})")
    print(f"    - dropped_state:     {total_dc['state']}  ({total_dc['state']/max(total_possible,1):.1%})")
    print(f"    - dropped_mid:       {total_dc['mid']}  ({total_dc['mid']/max(total_possible,1):.1%})")

    # Lunch break exclusion alone can cause ~18-20% drop rate (11:30-13:00 is 1.5h of 6.5h trading)
    # Coverage filter adds ~5%. Threshold set to 30% to accommodate these expected exclusions.
    if drop_rate > 0.30:
        raise ValueError(f"Drop rate {drop_rate:.1%} exceeds 30% threshold — check data quality")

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


def _build_one(date: str, workers: int = 1) -> str:
    """Build and write dataset for a single date. Returns status string."""
    out_dir  = os.path.join(_BASE, 'training', 'datasets')
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, f'drift_dataset_{date}.parquet')
    df = build_drift_dataset(date, workers=workers)
    _validate(df)
    df.to_parquet(out_path, index=False)
    print(f"[DriftDataset] Written to {out_path}")
    return f"{date} OK"


def main():
    parser = argparse.ArgumentParser(description='Build drift training dataset')
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--date',  help='Single trading date YYYYMMDD')
    group.add_argument('--dates', help='Comma-separated dates, e.g. 20251215,20251216')
    parser.add_argument('--workers', type=int, default=1,
                        help='Parallel worker processes (default 1). '
                             'Multi-date: date-level parallelism. '
                             'Single date: symbol-level parallelism.')
    args = parser.parse_args()

    dates = [args.date] if args.date else [d.strip() for d in args.dates.split(',')]

    if args.workers > 1 and len(dates) > 1:
        # Multi-date: date-level parallelism (symbol-serial within each job)
        import concurrent.futures
        print(f"[DriftDataset] Building {len(dates)} dates with {args.workers} workers...")
        with concurrent.futures.ProcessPoolExecutor(max_workers=args.workers) as ex:
            futures = {ex.submit(_build_one, d, 1): d for d in dates}
            for fut in concurrent.futures.as_completed(futures):
                d = futures[fut]
                try:
                    print(f"[DriftDataset] {fut.result()}")
                except Exception as e:
                    print(f"[DriftDataset] {d} FAILED: {e}")
    elif args.workers > 1 and len(dates) == 1:
        # Single date: symbol-level parallelism
        _build_one(dates[0], workers=args.workers)
    else:
        for d in dates:
            _build_one(d)


if __name__ == '__main__':
    main()
