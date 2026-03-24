"""Parent order analysis service — assembles analysis payloads."""

from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta
from typing import List, Optional, Tuple

import yaml

from monitor import db
from monitor.models import (
    AnalysisResponse,
    ChildOrderRecord,
    ExecutionProgressPoint,
    ParentOrderSummary,
    PriceTick,
)

logger = logging.getLogger(__name__)

_BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(__file__)))
_RESULTS_DIR = os.path.join(_BASE_DIR, "results")
_CONFIG_DIR = os.path.join(_BASE_DIR, "config")


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _side_str_to_int(side: str) -> int:
    return 1 if str(side).upper() in ("BUY", "1") else 2


def _load_results_yaml(version: str, trade_date: str) -> List[dict]:
    """Load results YAML for a given version and trade date."""
    path = os.path.join(_RESULTS_DIR, version, f"results_{trade_date}.yaml")
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        data = yaml.safe_load(f)
    return data.get("results", []) if data else []


def _load_parent_orders_yaml(trade_date: str, orders_tag: Optional[str]) -> List[dict]:
    """Load parent orders YAML config for a given trade date."""
    if orders_tag:
        path = os.path.join(_CONFIG_DIR, f"parent_orders_{orders_tag}_{trade_date}.yaml")
    else:
        path = os.path.join(_CONFIG_DIR, f"parent_orders_{trade_date}.yaml")
    if not os.path.exists(path):
        # Fallback: try without tag
        path = os.path.join(_CONFIG_DIR, f"parent_orders_{trade_date}.yaml")
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        data = yaml.safe_load(f)
    return data.get("parent_orders", []) if data else []


def _load_tca_benchmarks_yaml(trade_date: str, orders_tag: Optional[str]) -> dict:
    """Load tca_benchmarks YAML (order_id → {algo_inst_id, ...})."""
    candidates = []
    if orders_tag:
        candidates.append(os.path.join(_CONFIG_DIR, f"tca_benchmarks_{orders_tag}_{trade_date}.yaml"))
    candidates.append(os.path.join(_CONFIG_DIR, f"tca_benchmarks_{trade_date}.yaml"))
    for path in candidates:
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                data = yaml.safe_load(f)
            return data if isinstance(data, dict) else {}
    return {}


def _parse_time_to_iso(trade_date: str, time_str: str) -> str:
    """Convert YYYYMMDD and HH:MM:SS to ISO-8601 datetime string."""
    dt_str = f"{trade_date[:4]}-{trade_date[4:6]}-{trade_date[6:8]}T{time_str}"
    return dt_str


def _find_po_config(symbol: str, side_int: int, start_time_str: str,
                    parent_orders: List[dict]) -> Optional[dict]:
    """Find matching parent order config entry."""
    for po in parent_orders:
        po_side = int(po.get("side", 0))
        po_symbol = str(po.get("symbol", ""))
        po_start = str(po.get("start_time", ""))
        if po_symbol == symbol and po_side == side_int and po_start == start_time_str:
            return po
    return None


def _parse_order_id(order_id: str) -> Tuple[str, int, str]:
    """Parse order_id format '{symbol}_{side}_{HH:MM:SS}' into parts."""
    # order_id: SZ.300815_1_13:00:00 → symbol=SZ.300815, side=1, time=13:00:00
    # Split from the right to preserve symbol dots
    parts = order_id.rsplit("_", 2)
    if len(parts) != 3:
        raise ValueError(f"Cannot parse order_id: {order_id}")
    symbol, side_str, time_str = parts
    return symbol, int(side_str), time_str


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

async def get_parent_orders_for_run(
    run_id: str,
    task_id_filter: Optional[str] = None,
) -> List[ParentOrderSummary]:
    """Load all parent orders for a completed run."""
    run_row = await db.get_run(run_id)
    if run_row is None:
        raise ValueError(f"Run not found: {run_id}")
    if run_row["status"] not in ("complete", "error"):
        raise ValueError(f"Run is not completed (status={run_row['status']})")

    orders_tag = run_row.get("orders_tag") or ""

    tasks = await db.get_all_tasks(run_id=run_id)
    if task_id_filter:
        tasks = [t for t in tasks if t["task_id"] == task_id_filter]

    summaries: List[ParentOrderSummary] = []
    seen: set = set()

    for task in tasks:
        trade_date: str = task["trade_date"]
        tid: str = task["task_id"]

        parent_orders_cfg = _load_parent_orders_yaml(trade_date, orders_tag)

        for po in parent_orders_cfg:
            symbol = str(po.get("symbol", ""))
            side_int = int(po.get("side", 1))
            start_time_str = str(po.get("start_time", ""))
            end_time_str = str(po.get("end_time", ""))
            total_qty = int(po.get("total_volume", 0))

            if not symbol or not start_time_str:
                continue

            order_id = f"{symbol}_{side_int}_{start_time_str}"
            dedup_key = (trade_date, order_id)
            if dedup_key in seen:
                continue
            seen.add(dedup_key)

            start_iso = _parse_time_to_iso(trade_date, start_time_str)
            end_iso = _parse_time_to_iso(trade_date, end_time_str) if end_time_str else start_iso

            summaries.append(ParentOrderSummary(
                parent_order_id=order_id,
                symbol=symbol,
                side=side_int,
                total_qty=total_qty,
                start_time=start_iso,
                end_time=end_iso,
                run_id=run_id,
                trade_date=trade_date,
                task_id=tid,
            ))

    summaries.sort(key=lambda s: s.start_time)
    return summaries


async def _find_parent_order_context(parent_order_id: str) -> Optional[ParentOrderSummary]:
    """Scan all runs to find a parent order summary."""
    runs = await db.get_all_runs()
    for run_row in runs:
        try:
            orders = await get_parent_orders_for_run(run_row["run_id"])
        except ValueError:
            continue
        for order in orders:
            if order.parent_order_id == parent_order_id:
                return order
    return None


def _load_our_child_orders(version: str, trade_date: str,
                           parent_order_id: str) -> List[ChildOrderRecord]:
    """Load our child orders from parquet if available."""
    try:
        import pandas as pd
        path = os.path.join(_RESULTS_DIR, version, f"child_orders_{trade_date}.parquet")
        if not os.path.exists(path):
            return []
        df = pd.read_parquet(path)
        df = df[df["parent_order_id"] == parent_order_id]
        records = []
        for _, row in df.iterrows():
            submit_time = row.get("submit_time")
            if hasattr(submit_time, "isoformat"):
                submit_time = submit_time.isoformat()
            else:
                submit_time = str(submit_time)
            records.append(ChildOrderRecord(
                cl_id=str(row.get("cl_id", "")),
                parent_order_id=parent_order_id,
                symbol=str(row.get("symbol", "")),
                side=int(row.get("side", 1)),
                volume=int(row.get("volume", 0)),
                price=float(row.get("price", 0.0)),
                submit_time=submit_time,
                fill_status=str(row.get("fill_status", "active")),
                filled_volume=int(row.get("filled_volume", 0)),
                filled_turnover=float(row.get("filled_turnover", 0.0)),
                is_ours=True,
            ))
        return records
    except Exception as exc:
        logger.warning("Failed to load child orders parquet: %s", exc)
        return []


def _load_price_series(symbol: str, trade_date: str,
                       start_iso: str, end_iso: str) -> List[PriceTick]:
    """Load price ticks from HDB for the given time window."""
    try:
        import pandas as pd
        hdb_dir = os.environ.get("HDB_DATA_DIR", "D:/hdb_data")
        # Try common HDB structures
        candidates = [
            os.path.join(hdb_dir, trade_date, f"{symbol}.parquet"),
            os.path.join(hdb_dir, trade_date, f"{symbol.replace('.', '_')}.parquet"),
        ]
        path = next((p for p in candidates if os.path.exists(p)), None)
        if path is None:
            return []

        df = pd.read_parquet(path)
        # Filter by time window
        start_dt = datetime.fromisoformat(start_iso)
        end_dt = datetime.fromisoformat(end_iso)

        # Expect a 'timestamp' or 'time' column
        ts_col = "timestamp" if "timestamp" in df.columns else "time"
        df[ts_col] = pd.to_datetime(df[ts_col])
        df = df[(df[ts_col] >= start_dt) & (df[ts_col] <= end_dt)]

        ticks = []
        for _, row in df.iterrows():
            ts = row[ts_col]
            ts_str = ts.isoformat() if hasattr(ts, "isoformat") else str(ts)
            price_col = "price" if "price" in row else "mid_price"
            bid_col = "bid_price" if "bid_price" in row else "bid1"
            ask_col = "ask_price" if "ask_price" in row else "ask1"
            ticks.append(PriceTick(
                timestamp=ts_str,
                price=float(row.get(price_col, 0.0)),
                bid_price=float(row.get(bid_col, 0.0)),
                ask_price=float(row.get(ask_col, 0.0)),
                volume=int(row.get("volume", 0)),
            ))
        return ticks
    except Exception as exc:
        logger.warning("Failed to load HDB price series for %s: %s", symbol, exc)
        return []


def compute_progress_series(
    orders: List[ChildOrderRecord],
    total_qty: int,
    is_ours: bool,
) -> List[ExecutionProgressPoint]:
    """Compute cumulative execution progress from child order fills."""
    if not orders or total_qty <= 0:
        return []

    filled = [(o.submit_time, o.filled_volume) for o in orders if o.filled_volume > 0]
    filled.sort(key=lambda x: x[0])

    points = []
    cumulative = 0
    for ts, vol in filled:
        cumulative += vol
        pct = min(100.0, cumulative / total_qty * 100.0)
        points.append(ExecutionProgressPoint(
            timestamp=ts,
            cumulative_qty=cumulative,
            cumulative_pct=round(pct, 4),
            is_ours=is_ours,
        ))
    return points


async def get_parent_order_analysis(
    parent_order_id: str,
    run_id: Optional[str] = None,
    include_tca: bool = True,
    tca_tolerance_sec: int = 5,
) -> AnalysisResponse:
    """Get complete analysis data for a parent order."""
    if run_id:
        # Fast path: run_id known, no full scan needed
        orders = await get_parent_orders_for_run(run_id)
        parent_order = next((o for o in orders if o.parent_order_id == parent_order_id), None)
    else:
        parent_order = await _find_parent_order_context(parent_order_id)
    if parent_order is None:
        raise ValueError(f"Parent order not found: {parent_order_id}")

    run_row = await db.get_run(parent_order.run_id)
    version = run_row["version"] if run_row else "v1.0"
    trade_date = parent_order.trade_date

    # Load price series from HDB
    price_series = _load_price_series(
        parent_order.symbol, trade_date,
        parent_order.start_time, parent_order.end_time,
    )

    # Load our child orders from parquet
    our_orders = _load_our_child_orders(version, trade_date, parent_order_id)

    # Resolve algo_inst_id from parent orders config (direct mapping, no fuzzy matching)
    orders_tag = run_row.get("orders_tag") or "" if run_row else ""
    po_cfg_list = _load_parent_orders_yaml(trade_date, orders_tag)
    algo_inst_id: Optional[str] = None
    for po_cfg in po_cfg_list:
        cfg_id = f"{po_cfg.get('symbol')}_{po_cfg.get('side')}_{po_cfg.get('start_time')}"
        if cfg_id == parent_order_id:
            algo_inst_id = po_cfg.get("algo_inst_id") or None
            break

    # Fallback: check tca_benchmarks_{date}.yaml for existing configs without algo_inst_id
    if algo_inst_id is None:
        benchmarks = _load_tca_benchmarks_yaml(trade_date, orders_tag)
        entry = benchmarks.get(parent_order_id, {})
        algo_inst_id = entry.get("algo_inst_id") or None

    # Load TCA child orders
    tca_orders: Optional[List[ChildOrderRecord]] = None
    tca_unavailable_reason: Optional[str] = None
    has_tca_data = False

    if include_tca:
        if algo_inst_id is None:
            tca_unavailable_reason = "algo_inst_id not mapped — re-run generate_parent_orders.py"
        else:
            from monitor.services.tca_service import load_tca_child_orders
            start_dt = datetime.fromisoformat(parent_order.start_time)
            end_dt = datetime.fromisoformat(parent_order.end_time)
            tca_result = load_tca_child_orders(
                trade_date=trade_date,
                parent_order_id=parent_order_id,
                symbol=parent_order.symbol,
                start_time=start_dt,
                end_time=end_dt,
                tolerance_sec=tca_tolerance_sec,
                algo_inst_id=algo_inst_id,
            )
            if tca_result is None:
                tca_unavailable_reason = "TCA data files not found"
                has_tca_data = False
            elif len(tca_result) == 0:
                tca_unavailable_reason = "No matching TCA orders found"
                has_tca_data = False
            else:
                tca_orders = [ChildOrderRecord(**r) for r in tca_result]
                has_tca_data = True

    # Compute progress series.
    # TCA is a market benchmark: normalise by its own total filled volume so
    # both curves reach 100 % independently and show execution *pace*.
    our_progress = compute_progress_series(our_orders, parent_order.total_qty, is_ours=True)
    tca_progress: Optional[List[ExecutionProgressPoint]] = None
    if tca_orders:
        tca_total_qty = sum(o.filled_volume for o in tca_orders)
        tca_progress = compute_progress_series(tca_orders, tca_total_qty, is_ours=False)

    return AnalysisResponse(
        parent_order=parent_order,
        price_series=price_series,
        our_orders=our_orders,
        tca_orders=tca_orders,
        our_progress=our_progress,
        tca_progress=tca_progress,
        has_tca_data=has_tca_data,
        tca_unavailable_reason=tca_unavailable_reason,
        fuzzy_match_tolerance_sec=tca_tolerance_sec,
    )
