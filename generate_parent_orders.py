"""
Generate parent orders from real TCA data for TWAP strategy backtesting.

Reads institutional parent orders from TCA parquet files and writes:
  config/parent_orders_{date}.yaml   — parent orders for twap_strategy.py
  config/tca_benchmarks_{date}.yaml  — real institutional VWAPs for eval

Usage:
    python generate_parent_orders.py --date 20251219
    python generate_parent_orders.py --date 20251219 --max-orders 2000
    python generate_parent_orders.py --date 20251219 --sample-mode full
"""

import os
import sys
import yaml
import random
import argparse
import numpy as np
import pandas as pd
from typing import Optional

# DLL bootstrap — reuse optimal_execution venv
_venv_dir = os.path.abspath(
    os.path.join(os.path.dirname(__file__), '..', 'optimal_execution', '.venv')
)
_dll_path = os.path.join(_venv_dir, 'Lib', 'site-packages', 'hft_py',
                          'hft_c_lib', 'lib', 'release')
if os.path.exists(_dll_path):
    os.add_dll_directory(_dll_path)

from hdb import DB

TCA_DIR      = "D:/tca_data"
HDB_DIR      = "D:/hdb_data"
AUG_CONS     = 10000
LOW_PRICE_RAW  = int(10.0 * AUG_CONS)
WIDE_SPREAD_BPS = 12.0
OUTPUT_DIR   = os.path.join(os.path.dirname(os.path.realpath(__file__)), 'config')


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def hhmmssmmm_to_str(t: int) -> str:
    """Convert HHMMSSmmm integer to 'HH:MM:SS' string."""
    t = int(t)
    hh = t // 10000000
    mm = (t // 100000) % 100
    ss = (t // 1000) % 100
    return f"{hh:02d}:{mm:02d}:{ss:02d}"


def time_to_seconds(t) -> int:
    t = int(t)
    hh = t // 10000000
    mm = (t // 100000) % 100
    ss = (t // 1000) % 100
    return hh * 3600 + mm * 60 + ss


def hhmmssmmm_to_sec(t: int) -> float:
    t = int(t)
    hh = t // 10000000
    mm = (t // 100000) % 100
    ss = (t // 1000) % 100
    mmm = t % 1000
    return hh * 3600 + mm * 60 + ss + mmm / 1000.0


def _price_bucket(best_bid: float, best_ask: float) -> str:
    mid = (best_bid + best_ask) / 2.0 if best_bid > 0 and best_ask > 0 else 0.0
    spread_bps = (best_ask - best_bid) / mid * 10000.0 if mid > 0 else 0.0
    if mid <= LOW_PRICE_RAW or spread_bps >= WIDE_SPREAD_BPS:
        return "lowprice"
    return "normal"


def _load_tick_start_arrays(hdb_file, symbol: str):
    """Load tick data for a symbol; return None if data is dirty/missing."""
    try:
        task = hdb_file.open_read_task(symbols=[symbol], types=["SecurityTick"])
        items = task.read()
        task.close()
        if items is None or len(items) == 0:
            return None
        data = hdb_file.data_types[items["type_id"][0]].items_data(items["data"])
    except Exception:
        return None

    if data is None or len(data) == 0:
        return None

    times_int = data["time"].astype(np.int64)
    times_sec = np.array([hhmmssmmm_to_sec(t) for t in times_int], dtype=np.float64)
    trading_mask = (
        ((9 * 3600 + 30 * 60 <= times_sec) & (times_sec < 11 * 3600 + 30 * 60))
        | ((13 * 3600 <= times_sec) & (times_sec <= 15 * 3600))
    )
    if not trading_mask.any():
        return None

    times_sec = times_sec[trading_mask]
    data = data[trading_mask]
    bid1 = data["bid_price"][:, 0].astype(np.float64)
    ask1 = data["ask_price"][:, 0].astype(np.float64)
    valid = (bid1 > 0) & (ask1 > 0)
    if not valid.any():
        return None

    return {
        "time_sec": times_sec[valid],
        "bid1":     bid1[valid],
        "ask1":     ask1[valid],
    }


def _filter_dirty_book_symbols(parent_df: pd.DataFrame, date_str: str) -> pd.DataFrame:
    """Remove symbols with missing or zero bid/ask data in HDB."""
    if parent_df.empty:
        return parent_df.copy()

    db = DB(HDB_DIR)
    hdb_file = db.open_file(f"marketdata/tick_{date_str}", mode="r")
    clean_symbols = []
    try:
        for symbol in parent_df["symbol"].drop_duplicates().tolist():
            tick = _load_tick_start_arrays(hdb_file, symbol)
            if tick is not None:
                clean_symbols.append(symbol)
    finally:
        try:
            hdb_file.close()
        except Exception:
            pass

    out = parent_df[parent_df["symbol"].isin(set(clean_symbols))].copy()
    removed = len(parent_df) - len(out)
    print(f"After clean-book filter: {len(out)} parent orders (removed {removed})")
    return out


# ---------------------------------------------------------------------------
# Load and filter TCA pool
# ---------------------------------------------------------------------------

def _load_filtered_parent_pool(date_str: str,
                                min_qty: int,
                                min_duration_sec: int) -> Optional[pd.DataFrame]:
    """Load TCA parquets, apply eligibility filters, return filtered DataFrame."""
    info_path  = os.path.join(TCA_DIR, f"tca_info_{date_str}.paquet")
    child_path = os.path.join(TCA_DIR, f"tca_{date_str}.paquet")

    if not os.path.exists(info_path):
        print(f"TCA info file not found: {info_path}")
        return None
    if not os.path.exists(child_path):
        print(f"TCA child file not found: {child_path}")
        return None

    parent_df = pd.read_parquet(info_path)
    child_df  = pd.read_parquet(child_path)

    parent_df = parent_df.rename(columns={"CODE": "code"})
    parent_df = parent_df[
        parent_df["side"].isin([1, 2]) &
        parent_df["market"].isin([1, 2])
    ].copy()

    code_len = parent_df["code"].str.len()
    sh_mask  = (parent_df["market"] == 1) & (code_len == 6) & (
        parent_df["code"].str.startswith("60") | parent_df["code"].str.startswith("68"))
    sz_mask  = (parent_df["market"] == 2) & (code_len == 6) & (
        parent_df["code"].str.startswith("00") | parent_df["code"].str.startswith("30"))
    parent_df = parent_df[sh_mask | sz_mask].copy()

    prefix = parent_df["market"].map({1: "SH", 2: "SZ"})
    parent_df["symbol"] = prefix + "." + parent_df["code"]
    print(f"Loaded {len(parent_df)} A-share parent orders from TCA")

    # Aggregate child fills to get real execution VWAP
    child_agg = child_df.groupby("algo_inst_id").agg(
        filled_volume=("filled_volume", "sum"),
        filled_turnover=("filled_turnover", "sum"),
    ).reset_index()
    parent_df = parent_df.merge(child_agg, on="algo_inst_id", how="left")
    parent_df["filled_volume"]   = parent_df["filled_volume"].fillna(0).astype(int)
    parent_df["filled_turnover"] = parent_df["filled_turnover"].fillna(0.0)

    # Filters
    parent_df = parent_df[parent_df["order_qty"] >= min_qty].copy()
    parent_df = parent_df[
        (parent_df["start_time"] >= 93000000) &
        (parent_df["end_time"]   <= 150000000)
    ].copy()

    parent_df["start_sec"] = parent_df["start_time"].apply(time_to_seconds)
    parent_df["end_sec"]   = parent_df["end_time"].apply(time_to_seconds)

    lunch_start = 11 * 3600 + 30 * 60
    lunch_end   = 13 * 3600

    def adj_dur(row):
        s, e = row["start_sec"], row["end_sec"]
        d = e - s
        if s < lunch_start and e > lunch_end:
            d -= (lunch_end - lunch_start)
        return max(d, 0)

    parent_df["duration_sec"] = parent_df.apply(adj_dur, axis=1)
    parent_df = parent_df[parent_df["duration_sec"] >= min_duration_sec].copy()

    parent_df["real_completion"] = parent_df["filled_volume"] / parent_df["order_qty"]
    parent_df = parent_df[parent_df["real_completion"] >= 0.5].copy()
    print(f"After eligibility filter: {len(parent_df)} parent orders")

    if len(parent_df) == 0:
        return None

    # HDB availability filter
    try:
        db = DB(HDB_DIR)
        hdb_file = db.open_file(f"marketdata/tick_{date_str}", mode="r")
        ct = hdb_file.get_codelist("QSAG")
        available = set()
        for s in ct.symbols:
            if isinstance(s, bytes):
                s = s.decode("utf-8")
            available.add(s)
        hdb_file.close()
    except Exception as e:
        print(f"HDB not available for {date_str}: {e}")
        return None

    parent_df = parent_df[parent_df["symbol"].isin(available)].copy()
    print(f"After HDB filter: {len(parent_df)} parent orders")
    if len(parent_df) == 0:
        return None

    parent_df = _filter_dirty_book_symbols(parent_df, date_str)
    if len(parent_df) == 0:
        return None

    return parent_df


# ---------------------------------------------------------------------------
# Sampling modes
# ---------------------------------------------------------------------------

def _sample_legacy(parent_df: pd.DataFrame, max_orders: int, seed: int) -> pd.DataFrame:
    """Side-balanced with at most 2 orders per stock (original mode)."""
    half = max_orders // 2
    buy_pool  = parent_df[parent_df["side"] == 1].sample(frac=1, random_state=seed    ).reset_index(drop=True)
    sell_pool = parent_df[parent_df["side"] == 2].sample(frac=1, random_state=seed + 1).reset_index(drop=True)

    per_stock = {}

    def _pick(pool, target):
        result = []
        for _, row in pool.iterrows():
            sym = row["symbol"]
            cnt = per_stock.get(sym, 0)
            if cnt >= 2:
                continue
            per_stock[sym] = cnt + 1
            result.append(row)
            if len(result) >= target:
                break
        return result

    buys  = _pick(buy_pool,  half)
    sells = _pick(sell_pool, max_orders - len(buys))
    sampled = buys + sells
    random.shuffle(sampled)

    print(f"Sampled {len(sampled)} orders "
          f"(buy={len(buys)}, sell={len(sells)}) "
          f"across {len(per_stock)} stocks")
    if not sampled:
        return parent_df.iloc[0:0].copy()
    return pd.DataFrame(sampled).reset_index(drop=True)


def _sample_full(parent_df: pd.DataFrame) -> pd.DataFrame:
    """All eligible orders, sorted by symbol then start_time."""
    buy_n  = (parent_df["side"] == 1).sum()
    sell_n = (parent_df["side"] == 2).sum()
    print(f"Full mode: {len(parent_df)} orders (buy={buy_n}, sell={sell_n})")
    return parent_df.sort_values(["symbol", "start_time", "algo_inst_id"]).reset_index(drop=True)


# ---------------------------------------------------------------------------
# Main generation function
# ---------------------------------------------------------------------------

def generate_from_tca(
    date_str: str,
    max_orders: int = 2000,
    min_qty: int = 1000,
    min_duration_sec: int = 300,
    seed: int = 42,
    sample_mode: str = "legacy",
    output_tag: str = "",
    version: str = "",
):
    """Generate parent orders from TCA data and write YAML files."""
    random.seed(seed)
    np.random.seed(seed)

    parent_df = _load_filtered_parent_pool(date_str, min_qty=min_qty,
                                           min_duration_sec=min_duration_sec)
    if parent_df is None or parent_df.empty:
        print(f"No valid TCA parent orders for {date_str}")
        return None

    if sample_mode == "full":
        sampled_df = _sample_full(parent_df)
    else:
        sampled_df = _sample_legacy(parent_df, max_orders=max_orders, seed=seed)

    # Build YAML records
    parent_orders = []
    tca_benchmarks = {}
    used_order_ids = set()

    for row in sampled_df.to_dict(orient="records"):
        symbol = row["symbol"]
        side   = int(row["side"])
        lot    = 200 if symbol.startswith("SH.688") else 100
        total_volume = (int(row["order_qty"]) // lot) * lot
        if total_volume < lot:
            continue

        start_str = hhmmssmmm_to_str(row["start_time"])
        end_str   = hhmmssmmm_to_str(row["end_time"])
        base_order_id = f"{symbol}_{side}_{start_str}"
        order_id = base_order_id
        algo_inst_id = str(row["algo_inst_id"])
        if order_id in used_order_ids:
            order_id = f"{base_order_id}_{algo_inst_id}"
        suffix_idx = 2
        while order_id in used_order_ids:
            order_id = f"{base_order_id}_{algo_inst_id}_{suffix_idx}"
            suffix_idx += 1
        used_order_ids.add(order_id)

        parent_orders.append({
            'order_id':     order_id,
            'symbol':       symbol,
            'side':         side,
            'total_volume': total_volume,
            'start_time':   start_str,
            'end_time':     end_str,
            'window_type':  'tca_real',
            'algo_inst_id': algo_inst_id,
        })

        real_vwap = 0.0
        if row["filled_volume"] > 0:
            real_vwap = row["filled_turnover"] / row["filled_volume"] / AUG_CONS

        tca_benchmarks[order_id] = {
            'real_vwap_yuan':      float(real_vwap),
            'real_completion':     float(row["real_completion"]),
            'institution_fill_rate': float(row["real_completion"]),
            'algo_inst_id':        algo_inst_id,
        }

    buy_n  = sum(1 for o in parent_orders if o['side'] == 1)
    sell_n = sum(1 for o in parent_orders if o['side'] == 2)
    print(f"\nGenerated {len(parent_orders)} TCA parent orders "
          f"(buy={buy_n}, sell={sell_n})")

    # Save files — versioned dir takes priority over legacy config/
    _base = os.path.dirname(os.path.realpath(__file__))
    out_dir = (os.path.join(_base, 'results', version) if version else OUTPUT_DIR)
    os.makedirs(out_dir, exist_ok=True)

    tag_prefix  = f"parent_orders_{output_tag}"  if output_tag else "parent_orders"
    bench_prefix = f"tca_benchmarks_{output_tag}" if output_tag else "tca_benchmarks"

    po_path = os.path.join(out_dir, f'{tag_prefix}_{date_str}.yaml')
    with open(po_path, 'w', encoding='utf-8') as f:
        yaml.dump({
            'date':        date_str,
            'source':      'tca',
            'sample_mode': sample_mode,
            'output_tag':  output_tag,
            'parent_orders': parent_orders,
        }, f, default_flow_style=False, allow_unicode=True)
    print(f"Parent orders saved to {po_path}")

    bench_path = os.path.join(out_dir, f'{bench_prefix}_{date_str}.yaml')
    with open(bench_path, 'w', encoding='utf-8') as f:
        yaml.dump(tca_benchmarks, f, default_flow_style=False, allow_unicode=True)
    print(f"TCA benchmarks saved to {bench_path}")

    return po_path


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Generate parent orders from TCA data')
    parser.add_argument('--date',        type=str, default='20251219')
    parser.add_argument('--max-orders',  type=int, default=2000,
                        help='Max orders (legacy mode only)')
    parser.add_argument('--sample-mode', type=str, default='legacy',
                        choices=['legacy', 'full'])
    parser.add_argument('--output-tag',  type=str, default='')
    parser.add_argument('--version',     type=str, default='',
                        help='Write to results/{version}/ instead of config/')
    parser.add_argument('--min-qty',     type=int, default=1000)
    parser.add_argument('--min-duration',type=int, default=300)
    parser.add_argument('--seed',        type=int, default=42)
    args = parser.parse_args()

    generate_from_tca(
        args.date,
        max_orders=args.max_orders,
        min_qty=args.min_qty,
        min_duration_sec=args.min_duration,
        seed=args.seed,
        sample_mode=args.sample_mode,
        output_tag=args.output_tag,
        version=args.version,
    )
