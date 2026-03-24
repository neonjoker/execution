"""TCA data loading — direct lookup by algo_inst_id."""

from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

TCA_DIR = os.environ.get("TCA_DATA_DIR", "D:/tca_data")

# Module-level cache: trade_date → (tca_fills_df,)
_cache: Dict[str, object] = {}


def _load_tca_fills(trade_date: str):
    """Load and cache tca fills for a given trade date."""
    if trade_date in _cache:
        return _cache[trade_date]

    tca_path = os.path.join(TCA_DIR, f"tca_{trade_date}.paquet")
    if not os.path.exists(tca_path):
        logger.debug("TCA fills file not found: %s", tca_path)
        _cache[trade_date] = None
        return None

    try:
        import pandas as pd
        tca_fills = pd.read_parquet(tca_path)
        tca_fills.columns = [c.lower() for c in tca_fills.columns]
        _cache[trade_date] = tca_fills
        return tca_fills
    except Exception as exc:
        logger.warning("Failed to read TCA parquet: %s", exc)
        _cache[trade_date] = None
        return None


def _hhmmssmmm_to_seconds(v: float) -> float:
    """Convert HHMMSSMMM-encoded value to seconds since midnight."""
    n = int(v)
    hh = n // 10_000_000
    mm = (n % 10_000_000) // 100_000
    ss = (n % 100_000) // 1_000
    ms = n % 1_000
    return hh * 3600 + mm * 60 + ss + ms / 1000.0


def load_tca_child_orders(
    trade_date: str,
    parent_order_id: str,
    symbol: str,
    start_time: datetime,
    end_time: datetime,
    tolerance_sec: int = 5,
    algo_inst_id: Optional[str] = None,
) -> Optional[List[dict]]:
    """
    Load TCA child-order fills for a specific algo_inst_id.

    algo_inst_id must be provided (stored in parent_orders_{date}.yaml).
    Returns None if TCA data files are unavailable, [] if the algo has no fills.
    """
    if not algo_inst_id:
        logger.debug(
            "No algo_inst_id for %s — TCA lookup skipped. "
            "Re-run generate_parent_orders.py to populate the mapping.",
            parent_order_id,
        )
        return None

    tca_fills = _load_tca_fills(trade_date)
    if tca_fills is None:
        return None

    # Direct lookup — no matching, no scoring
    fills = tca_fills[tca_fills["algo_inst_id"].astype(str) == algo_inst_id].copy()
    if fills.empty:
        logger.debug("No fills found for algo_inst_id=%s", algo_inst_id)
        return []

    # Filter fills to our time window (with tolerance)
    midnight = start_time.replace(hour=0, minute=0, second=0, microsecond=0)
    our_start_sec = (start_time - midnight).total_seconds()
    our_end_sec = (end_time - midnight).total_seconds()

    ts_col = "create_time" if "create_time" in fills.columns else None
    if ts_col:
        fills["_ts_sec"] = fills[ts_col].apply(_hhmmssmmm_to_seconds)
        fills = fills[
            (fills["_ts_sec"] >= our_start_sec - tolerance_sec) &
            (fills["_ts_sec"] <= our_end_sec + tolerance_sec)
        ]

    if fills.empty:
        return []

    id_parts = parent_order_id.rsplit("_", 2)
    side_int = int(id_parts[1]) if len(id_parts) == 3 else 1

    result_records: List[dict] = []
    for i, (_, fill) in enumerate(fills.iterrows()):
        if ts_col:
            ts_dt = midnight + timedelta(seconds=float(fill["_ts_sec"]))
        else:
            ts_dt = start_time
        filled_vol = int(fill.get("filled_volume", 0))
        price = float(fill.get("price", 0.0)) / 10_000.0
        filled_turnover = float(fill.get("filled_turnover", 0.0)) / 10_000.0

        result_records.append({
            "cl_id": f"tca_{algo_inst_id}_{i}",
            "parent_order_id": parent_order_id,
            "symbol": symbol,
            "side": side_int,
            "volume": filled_vol,
            "price": price,
            "submit_time": ts_dt.isoformat(),
            "fill_status": "filled",
            "filled_volume": filled_vol,
            "filled_turnover": filled_turnover,
            "is_ours": False,
        })

    return result_records
