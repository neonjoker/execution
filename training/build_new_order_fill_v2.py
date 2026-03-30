"""
Build new_order_fill_v2 training dataset (enhanced v1.2).

Enhancement of build_fill_dataset.py:
- Uses StateBuilder with extended v1.2 signature (StepOrder data from HDB)
- Adds labels: fill_qty_10s, marketable_fill_proxy_1s, marketable_fill_proxy_3s
- Output: training/datasets/new_order_fill_v2_{date}.parquet

Usage:
    python training/build_new_order_fill_v2.py \
        --dates 20251215,20251216 \
        --workers 4 \
        --output training/datasets/new_order_fill_v2_{date}.parquet
"""

import os
import sys
import argparse
import logging
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime, timedelta

import numpy as np
from types import SimpleNamespace

_BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _BASE)
sys.path.insert(0, os.path.join(_BASE, '..', 'optimal_execution'))

# DLL bootstrap — reuse optimal_execution venv
_venv_dir = os.path.abspath(os.path.join(_BASE, '..', 'optimal_execution', '.venv'))
_dll_path = os.path.join(_venv_dir, 'Lib', 'site-packages', 'hft_py', 'hft_c_lib', 'lib', 'release')
if os.path.exists(_dll_path):
    os.add_dll_directory(_dll_path)

from hdb import DB

HDB_DIR  = "D:/hdb_data"
_AUG_CONS = 10000

logger = logging.getLogger(__name__)


# ── Time helpers ──────────────────────────────────────────────────────────────

def hhmmssmmm_to_sec(t: int) -> float:
    t = int(t)
    return (t // 10000000) * 3600 + ((t // 100000) % 100) * 60 + ((t // 1000) % 100) + (t % 1000) / 1000.0


def _vec_hhmmssmmm_to_sec(arr) -> np.ndarray:
    """Vectorized HHMMSSmmm integer array → float64 seconds array."""
    a = np.asarray(arr, dtype=np.int64)
    return ((a // 10000000) * 3600 +
            ((a // 100000) % 100) * 60 +
            ((a // 1000) % 100) +
            (a % 1000) / 1000.0).astype(np.float64)


def datetime_to_sec(dt: datetime) -> float:
    return dt.hour * 3600 + dt.minute * 60 + dt.second + dt.microsecond / 1e6


def sec_to_datetime(sec: float, trading_date: datetime) -> datetime:
    hh = int(sec // 3600)
    mm = int((sec % 3600) // 60)
    ss = int(sec % 60)
    us = int((sec % 1) * 1_000_000)
    return trading_date.replace(hour=hh, minute=mm, second=ss, microsecond=us)


# ── HDB data loader ───────────────────────────────────────────────────────────

def _decode_symbol_array(arr) -> np.ndarray:
    """Vectorized decode for HDB items['symbol']."""
    a = np.asarray(arr)
    if a.dtype.kind == 'S':
        return np.char.decode(a, 'utf-8')
    if a.dtype.kind == 'O' and len(a) and isinstance(a[0], (bytes, bytearray)):
        return np.char.decode(a.astype('S'), 'utf-8')
    return a.astype(str)


def _load_batch_data_from_file(hdb_file, batch_symbols: list, trading_date: datetime,
                               hdb_chunk: int = 10) -> dict:
    """
    Load SecurityTick, StepTrade, StepOrder for a batch of symbols.

    batch_symbols is split into chunks of hdb_chunk (default 50) for each HDB read call
    to bound peak memory per call. With hdb_chunk=50, each SecurityTick read returns
    ~50 × 5000 = 250K rows (~150 MB), which is safe even with multiple parallel workers.

    Returns dict: symbol -> (tick_times, tick_data, trade_times, trades_list, order_times, orders_list)
    Each component may be None if no data was found for that symbol.
    """
    raw_tick: dict = {}   # symbol -> parsed numpy record array
    raw_trd: dict  = {}   # symbol -> (raw_times_sec, trd_parsed)
    raw_ord: dict  = {}   # symbol -> (raw_ord_times_sec, ord_parsed)

    def _batch_read_chunk(symbols, type_name):
        """Issue one multi-symbol task for a small chunk; return (symbol_arr, parsed) or None."""
        if not symbols:
            return None
        try:
            task = hdb_file.open_read_task(symbols=symbols, types=[type_name])
            items = task.read()
            task.close()
            if items is None or len(items) == 0:
                return None
            sym_arr = _decode_symbol_array(items['symbol'])
            type_id = int(items['type_id'][0])
            parsed = hdb_file.data_types[type_id].items_data(items['data'])
            if parsed is None or len(parsed) == 0:
                return None
            return sym_arr, parsed
        except Exception as e:
            logger.debug("Batch read %s failed: %s", type_name, e)
            return None

    def _read_type_into(symbols, type_name, target: dict, demux_fn):
        """Read type_name for symbols in hdb_chunk-sized chunks; populate target dict."""
        for i in range(0, len(symbols), hdb_chunk):
            chunk = symbols[i: i + hdb_chunk]
            ret = _batch_read_chunk(chunk, type_name)
            if ret is None:
                continue
            sym_arr, parsed = ret
            for symbol in chunk:
                mask = sym_arr == symbol
                sub = parsed[mask]
                if len(sub) > 0:
                    target[symbol] = demux_fn(symbol, sub)

    sh_syms = [s for s in batch_symbols if s.startswith("SH.")]
    sz_syms = [s for s in batch_symbols if s.startswith("SZ.")]

    # SecurityTick — same type name for both markets
    _read_type_into(batch_symbols, "SecurityTick", raw_tick, lambda sym, sub: sub)

    # StepTrade (market-specific)
    _read_type_into(sh_syms, "SHStepTrade", raw_trd,
                    lambda sym, sub: (_vec_hhmmssmmm_to_sec(sub['trade_time']), sub))
    _read_type_into(sz_syms, "SZStepTrade", raw_trd,
                    lambda sym, sub: (_vec_hhmmssmmm_to_sec(sub['transact_time']), sub))

    # StepOrder (market-specific)
    _read_type_into(sh_syms, "SHStepOrder", raw_ord,
                    lambda sym, sub: (_vec_hhmmssmmm_to_sec(sub['order_time']), sub))
    _read_type_into(sz_syms, "SZStepOrder", raw_ord,
                    lambda sym, sub: (_vec_hhmmssmmm_to_sec(sub['transact_time']), sub))

    # Assemble per-symbol tuples
    result: dict = {}
    for symbol in batch_symbols:
        tick_times = tick_data = None
        trade_times = trades_list = None
        order_times = orders_list = None
        _sz_raw_times = _sz_raw_trd = None

        td = raw_tick.get(symbol)
        if td is not None:
            tick_times = _vec_hhmmssmmm_to_sec(td['time'])
            tick_data = td

        trd_entry = raw_trd.get(symbol)
        if trd_entry is not None:
            raw_times, trd = trd_entry
            trade_times, trades_list = _build_trade_list(raw_times, trd, symbol, trading_date)
            if not symbol.startswith("SH."):
                _sz_raw_times = raw_times
                _sz_raw_trd = trd

        ord_entry = raw_ord.get(symbol)
        if ord_entry is not None:
            raw_ord_times, ord_data = ord_entry
            order_times, orders_list = _build_order_list(
                raw_ord_times, ord_data, symbol, trading_date,
                _sz_raw_times, _sz_raw_trd)

        result[symbol] = (tick_times, tick_data, trade_times, trades_list, order_times, orders_list)

    return result


def _build_trade_list(raw_times, trd, symbol, trading_date):
    """Convert HDB numpy record array to pre-built trade list; filter SZ cancels."""
    is_sh = symbol.startswith("SH.")
    dtype_names = set(trd.dtype.names)
    result_times = []
    result = []
    has_offer = 'offer_appl_seq_num' in dtype_names
    has_bid   = 'bid_appl_seq_num'   in dtype_names
    for i in range(len(raw_times)):
        row = trd[i]
        t_sec = float(raw_times[i])
        if is_sh:
            price     = float(row['trade_price']) / _AUG_CONS
            volume    = int(row['trade_qty'])
            flag      = int(row['bs_flag'])
            direction = 1 if flag == 66 else (-1 if flag == 83 else 0)
        else:
            if int(row['exec_type']) == 67:
                continue  # skip SZ cancels
            price     = float(row['last_px']) / _AUG_CONS
            volume    = int(row['last_qty'])
            offer_seq = int(row['offer_appl_seq_num']) if has_offer else -1
            bid_seq   = int(row['bid_appl_seq_num'])   if has_bid   else -1
            direction = 1 if offer_seq == 0 else (-1 if bid_seq == 0 else 0)
        result_times.append(t_sec)
        result.append({'trade_time': sec_to_datetime(t_sec, trading_date),
                       'price': price, 'volume': volume, 'direction': direction})
    return np.array(result_times, dtype=np.float64), result


def _build_sz_cancel_list(raw_times, trd, trading_date):
    """Extract SZ cancel events (exec_type==67) from SZStepTrade as order-cancel dicts."""
    dtype_names = set(trd.dtype.names)
    has_last_qty  = 'last_qty'            in dtype_names
    has_offer     = 'offer_appl_seq_num'  in dtype_names
    has_bid       = 'bid_appl_seq_num'    in dtype_names
    result_times = []
    result = []
    for i in range(len(raw_times)):
        row = trd[i]
        if int(row['exec_type']) != 67:
            continue
        t_sec = float(raw_times[i])
        qty = int(row['last_qty']) if has_last_qty else 0
        if qty <= 0:
            continue
        offer_seq = int(row['offer_appl_seq_num']) if has_offer else -1
        bid_seq   = int(row['bid_appl_seq_num'])   if has_bid   else -1
        if bid_seq > 0 and offer_seq == 0:
            side = 1
        elif offer_seq > 0 and bid_seq == 0:
            side = -1
        else:
            side = 0
        result_times.append(t_sec)
        result.append({'ts': sec_to_datetime(t_sec, trading_date),
                       'side': side, 'qty': qty, 'is_add': False})
    return (np.array(result_times, dtype=np.float64) if result_times else np.array([], dtype=np.float64),
            result)


def _build_order_list(raw_times, ord_data, symbol, trading_date,
                      sz_trade_raw_times=None, sz_trade_raw=None):
    """Convert HDB StepOrder numpy record array to order-event dicts, merging SZ cancels."""
    is_sh = symbol.startswith("SH.")
    dtype_names = set(ord_data.dtype.names)
    has_order_qty  = 'order_qty' in dtype_names
    has_qty        = 'qty'       in dtype_names
    has_order_type = 'order_type' in dtype_names
    has_ord_type   = 'ord_type'   in dtype_names
    has_bs_flag    = 'bs_flag'    in dtype_names
    has_side       = 'side'       in dtype_names
    has_bid_no     = 'bid_no'     in dtype_names
    result_times = []
    result = []
    for i in range(len(raw_times)):
        row = ord_data[i]
        t_sec = float(raw_times[i])
        if has_order_qty:
            qty = int(row['order_qty'])
        elif has_qty:
            qty = int(row['qty'])
        else:
            qty = 0
        if qty <= 0:
            continue
        if is_sh:
            if has_order_type:
                ord_type = int(row['order_type'])
            elif has_ord_type:
                ord_type = int(row['ord_type'])
            else:
                ord_type = 65
            is_add = (ord_type == 65)
            side = 0
            if has_bs_flag:
                bs = int(row['bs_flag'])
                side = 1 if bs == 66 else (-1 if bs == 83 else 0)
            elif has_side:
                s = int(row['side'])
                side = 1 if s == 1 else (-1 if s in (2, -1) else 0)
        else:
            is_add = True
            if has_side:
                s = int(row['side'])
                side = 1 if s == 1 else (-1 if s in (2, -1) else 0)
            elif has_bid_no:
                side = 1 if int(row['bid_no']) != 0 else -1
            else:
                side = 0
        result_times.append(t_sec)
        result.append({'ts': sec_to_datetime(t_sec, trading_date),
                       'side': side, 'qty': qty, 'is_add': is_add})
    # Merge SZ cancel events from StepTrade (exec_type==67)
    if not is_sh and sz_trade_raw_times is not None and sz_trade_raw is not None:
        cancel_t, cancel_ev = _build_sz_cancel_list(sz_trade_raw_times, sz_trade_raw, trading_date)
        if len(cancel_t) > 0:
            all_t = result_times + cancel_t.tolist()
            all_ev = result + cancel_ev
            paired = sorted(zip(all_t, all_ev), key=lambda x: x[0])
            result_times, result = zip(*paired)
            result_times = list(result_times)
            result = list(result)
    return (np.array(result_times, dtype=np.float64) if result_times else np.array([], dtype=np.float64),
            result)


def _recent_orders_from_list(order_times_sec, orders_list, t_sec, window_sec=60):
    """Return order-event dicts in [t_sec - window_sec, t_sec)."""
    if order_times_sec is None or orders_list is None or len(order_times_sec) == 0:
        return []
    lo = int(np.searchsorted(order_times_sec, t_sec - window_sec, side='left'))
    hi = int(np.searchsorted(order_times_sec, t_sec, side='left'))
    return orders_list[lo:hi]


# ── Tick/trade lookup helpers ─────────────────────────────────────────────────

def _tick_snap_at_sec(tick_data, tick_times_sec, t_sec):
    """Return tick dict at or before t_sec using binary search."""
    if tick_data is None or tick_times_sec is None or len(tick_times_sec) == 0:
        return None
    idx = int(np.searchsorted(tick_times_sec, t_sec, side='right')) - 1
    if idx < 0:
        return None
    row = tick_data[idx]
    return {
        'bid_price': row['bid_price'].tolist(),
        'ask_price': row['ask_price'].tolist(),
        'bid_vol':   row['bid_vol'].tolist(),
        'ask_vol':   row['ask_vol'].tolist(),
        'time_sec':  float(tick_times_sec[idx]),
    }


def _tick_snap_at_sec_cached(tick_data, tick_times_sec, t_sec, cache: dict):
    """Return tick dict at or before t_sec; cache results by tick index."""
    if tick_data is None or tick_times_sec is None or len(tick_times_sec) == 0:
        return None
    idx = int(np.searchsorted(tick_times_sec, t_sec, side='right')) - 1
    if idx < 0:
        return None
    snap = cache.get(idx)
    if snap is None:
        row = tick_data[idx]
        snap = {
            'bid_price': row['bid_price'].tolist(),
            'ask_price': row['ask_price'].tolist(),
            'bid_vol':   row['bid_vol'].tolist(),
            'ask_vol':   row['ask_vol'].tolist(),
            'time_sec':  float(tick_times_sec[idx]),
        }
        cache[idx] = snap
    return snap


def _recent_trades_from_list(trade_times_sec, trades_list, t_sec, window_sec=30):
    """Return trade dicts in [t_sec - window_sec, t_sec)."""
    if trade_times_sec is None or len(trade_times_sec) == 0:
        return []
    lo = int(np.searchsorted(trade_times_sec, t_sec - window_sec, side='left'))
    hi = int(np.searchsorted(trade_times_sec, t_sec, side='left'))
    return trades_list[lo:hi]


# ── Label computation ─────────────────────────────────────────────────────────

def _compute_fill_labels(trade_times_sec, trades_list, submit_sec,
                         order_price: float, order_qty: int, side: int) -> dict:
    """Compute fill labels from post-submission trades (numpy arrays)."""
    zeros = {
        'fill_prob_5s': 0.0, 'fill_ratio_5s': 0.0,
        'fill_qty_5s': 0.0,  'fill_qty_10s': 0.0,
        'marketable_fill_proxy_1s': 0.0, 'marketable_fill_proxy_3s': 0.0,
    }
    try:
        if trade_times_sec is None or len(trade_times_sec) == 0:
            return zeros

        lo_base = int(np.searchsorted(trade_times_sec, submit_sec, side='right'))
        hi_1s   = int(np.searchsorted(trade_times_sec, submit_sec + 1.0,  side='right'))
        hi_3s   = int(np.searchsorted(trade_times_sec, submit_sec + 3.0,  side='right'))
        hi_5s   = int(np.searchsorted(trade_times_sec, submit_sec + 5.0,  side='right'))
        hi_10s  = int(np.searchsorted(trade_times_sec, submit_sec + 10.0, side='right'))

        def passive_fill_qty(lo, hi, price, s):
            qty = 0.0
            for t in trades_list[lo:hi]:
                if s == 1 and t['price'] <= price + 0.005:
                    qty += t['volume']
                elif s == 2 and t['price'] >= price - 0.005:
                    qty += t['volume']
            return min(qty, order_qty)

        qty_5s  = passive_fill_qty(lo_base, hi_5s,  order_price, side)
        qty_10s = passive_fill_qty(lo_base, hi_10s, order_price, side)
        mkt_1s  = float(sum(t['volume'] for t in trades_list[lo_base:hi_1s]))
        mkt_3s  = float(sum(t['volume'] for t in trades_list[lo_base:hi_3s]))

        return {
            'fill_prob_5s':             float(qty_5s > 0),
            'fill_ratio_5s':            float(qty_5s / max(order_qty, 1)),
            'fill_qty_5s':              qty_5s,
            'fill_qty_10s':             qty_10s,
            'marketable_fill_proxy_1s': mkt_1s,
            'marketable_fill_proxy_3s': mkt_3s,
        }
    except Exception as exc:
        logger.debug("Label computation failed: %s", exc)
        return zeros


# ── Dataset builder ───────────────────────────────────────────────────────────

def _load_parent_totals(date_str: str) -> dict:
    """Load parent_orders YAML and return {order_id: total_volume} mapping."""
    import yaml
    candidates = [
        os.path.join(_BASE, 'config', f'parent_orders_{date_str}.yaml'),
        os.path.join(_BASE, '..', 'optimal_execution', 'config',
                     f'parent_orders_{date_str}.yaml'),
    ]
    for path in candidates:
        if os.path.exists(path):
            with open(path, encoding='utf-8') as f:
                data = yaml.safe_load(f)
            return {po.get('order_id', ''): int(po.get('total_volume', 0))
                    for po in data.get('parent_orders', [])}
    return {}


def build_date(date_str: str, output_template: str, results_dir: str = None,
               symbol_batch_size: int = 20) -> str:
    """Build dataset for a single date. Returns output path."""
    import pandas as pd
    from features.state_builder import StateBuilder
    from modules.parent_order import ParentOrder

    output_path = output_template.replace('{date}', date_str)
    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)

    import pyarrow as pa
    import pyarrow.parquet as pq
    state_builder = StateBuilder()
    trading_date = datetime.strptime(date_str, '%Y%m%d')
    _pq_writer = None
    _total_rows = 0

    _results_dir = results_dir if results_dir else os.path.join(_BASE, 'results', 'v1.3')
    try:
        child_orders_path = os.path.join(_results_dir,
                                         f'child_orders_{date_str}.parquet')
        if not os.path.exists(child_orders_path):
            logger.warning("Child orders not found for %s: %s", date_str, child_orders_path)
            return output_path

        child_df = pd.read_parquet(child_orders_path)
        parent_totals = _load_parent_totals(date_str)

        # Precompute parent-child structures (itertuples, no iterrows)
        children_by_parent: dict = {}
        for row in child_df.itertuples(index=False):
            oid = str(row.parent_order_id)
            children_by_parent.setdefault(oid, []).append(row)
        for oid in children_by_parent:
            children_by_parent[oid].sort(key=lambda r: r.submit_time)

        # O(1) lookup: child index within parent + prefix cumulative filled
        child_idx_lookup: dict = {}   # (oid, cl_id_str) -> int
        prefix_filled: dict = {}      # oid -> list[int]
        for oid, siblings in children_by_parent.items():
            cum = 0
            pfx = []
            for i, r in enumerate(siblings):
                child_idx_lookup[(oid, str(r.cl_id))] = i
                pfx.append(cum)
                fv = r.filled_volume
                cum += int(fv) if fv is not None else 0
            prefix_filled[oid] = pfx

        symbols = child_df['symbol'].unique().tolist()

        # Open HDB file once for the entire date
        db = DB(HDB_DIR)
        hdb_file = db.open_file(f"marketdata/tick_{date_str}", mode="r")
        try:
            for batch_start in range(0, len(symbols), symbol_batch_size):
                batch_symbols = symbols[batch_start: batch_start + symbol_batch_size]
                batch_cache = _load_batch_data_from_file(hdb_file, batch_symbols, trading_date)
                batch_rows = []
                for symbol in batch_symbols:
                    sym_orders = child_df[child_df['symbol'] == symbol]
                    if sym_orders.empty:
                        continue

                    tick_times, tick_data, trade_times, trades_list, order_times, orders_list = \
                        batch_cache[symbol]

                    if tick_data is None:
                        continue

                    tick_snap_cache: dict = {}

                    for child in sym_orders.itertuples(index=False):
                        submit_ts = pd.to_datetime(child.submit_time)
                        if submit_ts is None or pd.isna(submit_ts):
                            continue
                        submit_sec = datetime_to_sec(submit_ts)
                        oid = str(child.parent_order_id)
                        cl_id_str = str(child.cl_id)

                        tick_snapshot = _tick_snap_at_sec_cached(
                            tick_data, tick_times, submit_sec, tick_snap_cache)
                        if tick_snapshot is None:
                            continue

                        recent_trades = _recent_trades_from_list(
                            trade_times, trades_list or [], submit_sec, window_sec=30)
                        recent_orders = _recent_orders_from_list(
                            order_times, orders_list, submit_sec, window_sec=60)

                        # O(1) ledger reconstruction
                        child_idx = child_idx_lookup.get((oid, cl_id_str), 0)
                        pfx_list = prefix_filled.get(oid, [])
                        cum_filled = pfx_list[child_idx] if child_idx < len(pfx_list) else 0
                        total_vol_parent = parent_totals.get(oid, int(child.volume))
                        ledger = SimpleNamespace(
                            cum_filled_qty=cum_filled,
                            live_working_qty=0,
                            cancel_pending_qty=0,
                            available_to_send_qty=max(0, total_vol_parent - cum_filled),
                        )

                        try:
                            po = ParentOrder(
                                symbol=symbol,
                                side=int(child.side),
                                total_volume=total_vol_parent,
                                start_time=trading_date.replace(hour=9, minute=30),
                                end_time=trading_date.replace(hour=14, minute=57),
                                order_id=oid,
                            )
                            po.filled_volume = 0
                            state = state_builder.build(
                                po, submit_ts, {symbol: tick_snapshot},
                                int(child.volume), recent_trades, trading_date,
                                ledger=ledger,
                                recent_orders=recent_orders,
                            )
                            if state is None:
                                continue
                        except Exception as exc:
                            logger.debug("StateBuilder failed for child %s: %s",
                                         child.cl_id, exc)
                            continue

                        labels = _compute_fill_labels(
                            trade_times, trades_list or [],
                            submit_sec,
                            float(child.price),
                            int(child.volume),
                            int(child.side),
                        )

                        row = {
                            'trade_date':      date_str,
                            'symbol':          symbol,
                            'parent_order_id': child.parent_order_id,
                            'child_order_id':  child.cl_id,
                            'submit_ts':       submit_ts,
                            'dataset_version': 'new_order_fill_v3',
                            'source_results_dir': _results_dir,
                            'order_qty':       int(child.volume),
                            'order_price':     float(child.price),
                            'action_type':     'PLACE_PASSIVE_BEST',
                            'is_passive':      1,
                            'is_cross':        0,
                        }
                        row.update(state)
                        row.update(labels)
                        batch_rows.append(row)

                if batch_rows:
                    _df = pd.DataFrame(batch_rows)
                    _tbl = pa.Table.from_pandas(_df, preserve_index=False)
                    if _pq_writer is None:
                        _pq_writer = pq.ParquetWriter(output_path, _tbl.schema)
                    _pq_writer.write_table(_tbl)
                    _total_rows += len(batch_rows)
                del batch_rows, batch_cache
        finally:
            try:
                hdb_file.close()
            except Exception:
                pass

    except Exception as exc:
        logger.error("Error building dataset for %s: %s", date_str, exc, exc_info=True)

    if _pq_writer is not None:
        try:
            _pq_writer.close()
        except Exception:
            pass
    if _total_rows > 0:
        print(f"[{date_str}] Wrote {_total_rows} rows to {output_path}")
    else:
        print(f"[{date_str}] No rows generated")

    return output_path


def main():
    logging.basicConfig(level=logging.INFO,
                        format='%(asctime)s %(levelname)s %(message)s')
    parser = argparse.ArgumentParser(description='Build new_order_fill_v2 dataset')
    parser.add_argument('--dates',             required=True, help='Comma-separated dates YYYYMMDD')
    parser.add_argument('--workers',           type=int, default=4)
    parser.add_argument('--output',            default='training/datasets/new_order_fill_v3_{date}.parquet')
    parser.add_argument('--results-dir',       default=None, help='Results directory containing child_orders parquets')
    parser.add_argument('--symbol-batch-size', type=int, default=20,
                        help='Number of symbols to process per HDB batch (default: 20)')
    args = parser.parse_args()

    dates = [d.strip() for d in args.dates.split(',')]
    output_tpl = os.path.join(_BASE, args.output) if not os.path.isabs(args.output) else args.output
    results_dir = args.results_dir
    batch_size = args.symbol_batch_size

    if args.workers > 1 and len(dates) > 1:
        with ProcessPoolExecutor(max_workers=args.workers) as ex:
            futs = {ex.submit(build_date, d, output_tpl, results_dir, batch_size): d for d in dates}
            for fut in as_completed(futs):
                date = futs[fut]
                try:
                    fut.result()
                except Exception as exc:
                    print(f"[ERROR] {date}: {exc}")
    else:
        for d in dates:
            build_date(d, output_tpl, results_dir, batch_size)


if __name__ == '__main__':
    main()
