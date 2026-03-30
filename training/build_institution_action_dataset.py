"""
Build institution action distillation dataset from real TCA child-order data.

Usage:
    python training/build_institution_action_dataset.py --dates 20251219 --workers 4
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

_BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _BASE)
sys.path.insert(0, os.path.join(_BASE, '..', 'optimal_execution'))

from modules.parent_order import ParentOrder
from execution.order_state_machine import OrderStateMachine
from features.state_builder import StateBuilder
from training.build_new_order_fill_v2 import (
    _load_batch_data_from_file,
    _recent_orders_from_list,
    _recent_trades_from_list,
    _tick_snap_at_sec_cached,
    datetime_to_sec,
    hhmmssmmm_to_sec,
    sec_to_datetime,
)
from hdb import DB

TCA_DIR = 'D:/tca_data'
HDB_DIR = 'D:/hdb_data'
logger = logging.getLogger(__name__)

def _format_symbol(market: int, code: str) -> str:
    code = str(code).zfill(6)
    return f"{'SH' if int(market) == 1 else 'SZ'}.{code}"


def _normalize_child_df(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    out['symbol'] = out.apply(lambda r: _format_symbol(r['market'], r['code']), axis=1)
    out['create_time'] = out['create_time'].astype('int64')
    out['finish_time'] = out['finish_time'].fillna(out['create_time']).astype('int64')
    out['qty'] = out['qty'].fillna(0).astype(int)
    out['filled_volume'] = out['filled_volume'].fillna(0).astype(int)
    out['price'] = out['price'].fillna(0.0).astype(float) / 10000.0
    return out


def _classify_placement_action(side: int, price: float, tick_snapshot: dict | None) -> str:
    if not tick_snapshot:
        return 'PLACE_PASSIVE_BEST'
    bid1 = float(tick_snapshot['bid_price'][0]) / 10000.0 if tick_snapshot.get('bid_price') else 0.0
    ask1 = float(tick_snapshot['ask_price'][0]) / 10000.0 if tick_snapshot.get('ask_price') else 0.0
    if bid1 <= 0 or ask1 <= 0:
        return 'PLACE_PASSIVE_BEST'
    tick = 0.01
    if side == 1:
        if price >= ask1 - 1e-6:
            return 'PLACE_AGGRESSIVE_CROSS'
        if price >= bid1 + tick - 1e-6:
            return 'PLACE_PASSIVE_IMPROVE'
        return 'PLACE_PASSIVE_BEST'
    if price <= bid1 + 1e-6:
        return 'PLACE_AGGRESSIVE_CROSS'
    if price <= ask1 - tick + 1e-6:
        return 'PLACE_PASSIVE_IMPROVE'
    return 'PLACE_PASSIVE_BEST'


def _map_action_label(side: int, price: float, tick_snapshot: dict | None,
                      has_active_before: bool) -> str:
    placement = _classify_placement_action(side, price, tick_snapshot)
    if not has_active_before:
        return placement
    if placement == 'PLACE_AGGRESSIVE_CROSS':
        return 'CANCEL_AND_CROSS'
    return 'CANCEL_AND_REPRICE_PASSIVE'


def _blank_sample_times(start_sec: float, end_sec: float, event_secs: list[float], step_sec: float = 60.0) -> list[float]:
    if end_sec <= start_sec:
        return []
    result = []
    event_arr = np.array(sorted(event_secs), dtype=np.float64) if event_secs else np.array([], dtype=np.float64)
    t = start_sec
    while t <= end_sec:
        if len(event_arr) == 0 or np.min(np.abs(event_arr - t)) > 10.0:
            result.append(t)
        t += step_sec
    return result


def _build_state(po: ParentOrder, obs_ts: datetime, tick_snapshot: dict, recent_trades: list,
                 recent_orders: list, target_qty: int, cum_filled: int, active_child: dict | None,
                 trading_date: datetime, state_builder: StateBuilder) -> dict | None:
    ledger = SimpleNamespace(
        cum_filled_qty=int(cum_filled),
        live_working_qty=int(active_child['remaining_qty']) if active_child else 0,
        cancel_pending_qty=0,
        available_to_send_qty=max(0, target_qty - cum_filled - (int(active_child['remaining_qty']) if active_child else 0)),
    )
    state_machine = None
    if active_child is not None:
        state_machine = OrderStateMachine()
        cl_id = str(active_child['order_id'])
        state_machine.register(cl_id, po.order_id, int(active_child['qty']), active_child['create_dt'], float(active_child['price']))
        state_machine.transition_to_working(cl_id, active_child['create_dt'])
    state = state_builder.build(
        po,
        obs_ts,
        {po.symbol: tick_snapshot},
        int(active_child['remaining_qty']) if active_child else 0,
        recent_trades,
        trading_date,
        ledger=ledger,
        state_machine=state_machine,
        recent_orders=recent_orders,
    )
    return state


def build_date(date_str: str, output_template: str, symbol_batch_size: int = 20,
               max_parents: int | None = None, blank_interval_sec: float = 60.0) -> str:
    output_path = output_template.replace('{date}', date_str)
    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    temp_output_path = output_path + '.tmp'
    if os.path.exists(temp_output_path):
        os.remove(temp_output_path)
    info_path = os.path.join(TCA_DIR, f'tca_info_{date_str}.paquet')
    child_path = os.path.join(TCA_DIR, f'tca_{date_str}.paquet')
    if not os.path.exists(info_path) or not os.path.exists(child_path):
        logger.warning('Missing TCA data for %s', date_str)
        return output_path

    info_df = pd.read_parquet(info_path)
    child_df = _normalize_child_df(pd.read_parquet(child_path))
    info_df = info_df.rename(columns={'CODE': 'code'}).copy()
    info_df['symbol'] = info_df.apply(lambda r: _format_symbol(r['market'], r['code']), axis=1)
    merged = child_df.merge(
        info_df[['algo_inst_id', 'trade_date', 'symbol', 'side', 'order_qty', 'start_time', 'end_time']],
        on=['algo_inst_id', 'trade_date', 'symbol', 'side'],
        how='inner',
    )
    if merged.empty:
        logger.warning('No institution child rows after merge for %s', date_str)
        return output_path

    if max_parents is not None and max_parents > 0:
        keep_ids = merged['algo_inst_id'].drop_duplicates().head(max_parents).tolist()
        merged = merged[merged['algo_inst_id'].isin(set(keep_ids))].copy()

    merged = merged.sort_values(['symbol', 'algo_inst_id', 'create_time', 'order_id']).reset_index(drop=True)
    trading_date = datetime.strptime(date_str, '%Y%m%d')
    state_builder = StateBuilder()
    symbols = sorted(merged['symbol'].dropna().unique().tolist())
    writer = None
    total_rows = 0
    build_succeeded = False

    def _flush_rows(buffer: list[dict]) -> tuple[object, int]:
        nonlocal writer, total_rows
        if not buffer:
            return writer, total_rows
        table = pa.Table.from_pandas(pd.DataFrame(buffer), preserve_index=False)
        if writer is None:
            writer = pq.ParquetWriter(temp_output_path, table.schema)
        writer.write_table(table)
        total_rows += len(buffer)
        buffer.clear()
        return writer, total_rows

    db = DB(HDB_DIR)
    hdb_file = db.open_file(f'marketdata/tick_{date_str}', mode='r')
    try:
        for batch_start in range(0, len(symbols), symbol_batch_size):
            batch_symbols = symbols[batch_start: batch_start + symbol_batch_size]
            batch_cache = _load_batch_data_from_file(hdb_file, batch_symbols, trading_date)
            batch_rows: list[dict] = []
            for symbol in batch_symbols:
                sym_df = merged[merged['symbol'] == symbol]
                if sym_df.empty:
                    continue
                tick_times, tick_data, trade_times, trades_list, order_times, orders_list = batch_cache[symbol]
                if tick_data is None:
                    continue
                tick_cache: dict = {}
                for algo_inst_id, parent_df in sym_df.groupby('algo_inst_id'):
                    parent_df = parent_df.sort_values(['create_time', 'order_id']).reset_index(drop=True)
                    target_qty = int(parent_df['order_qty'].iloc[0])
                    side = int(parent_df['side'].iloc[0])
                    start_sec = hhmmssmmm_to_sec(int(parent_df['start_time'].iloc[0]))
                    end_sec = hhmmssmmm_to_sec(int(parent_df['end_time'].iloc[0]))
                    po = ParentOrder(
                        symbol=symbol,
                        side=side,
                        total_volume=target_qty,
                        start_time=sec_to_datetime(start_sec, trading_date),
                        end_time=sec_to_datetime(end_sec, trading_date),
                        order_id=str(algo_inst_id),
                    )
                    cum_filled = 0
                    active_child = None
                    event_secs: list[float] = []
                    for idx, child in enumerate(parent_df.itertuples(index=False)):
                        create_sec = hhmmssmmm_to_sec(int(child.create_time))
                        finish_sec = hhmmssmmm_to_sec(int(child.finish_time))
                        create_dt = sec_to_datetime(create_sec, trading_date)
                        tick_snapshot = _tick_snap_at_sec_cached(tick_data, tick_times, create_sec, tick_cache)
                        if tick_snapshot is None:
                            continue
                        event_secs.append(create_sec)
                        has_active_before = active_child is not None and active_child['finish_sec'] > create_sec
                        recent_trades = _recent_trades_from_list(trade_times, trades_list or [], create_sec, window_sec=30)
                        recent_orders = _recent_orders_from_list(order_times, orders_list, create_sec, window_sec=60)
                        state = _build_state(
                            po, create_dt, tick_snapshot, recent_trades, recent_orders,
                            target_qty, cum_filled, active_child if has_active_before else None,
                            trading_date, state_builder,
                        )
                        if state is None:
                            continue
                        remaining_parent = max(0, target_qty - cum_filled)
                        opp_depth_1 = max(1, int(state.get('opp_depth_1', 0)))
                        trade_volume_10s = max(1, int(state.get('trade_volume_10s', 0)))
                        action_label = _map_action_label(side, float(child.price), tick_snapshot, has_active_before)
                        row = {
                            'trade_date': date_str,
                            'symbol': symbol,
                            'institution_parent_id': str(algo_inst_id),
                            'decision_ts': create_dt,
                            'dataset_version': 'institution_action_distill_v1.3',
                            'sample_type': 'EVENT',
                            'action_label': action_label,
                            'inst_child_qty': int(child.qty),
                            'inst_child_qty_ratio_remaining': float(int(child.qty) / max(remaining_parent, 1)),
                            'inst_child_qty_ratio_depth1': float(int(child.qty) / opp_depth_1),
                            'inst_child_qty_ratio_trade10s': float(int(child.qty) / trade_volume_10s),
                            'has_active_order': int(has_active_before),
                            'institution_parent_progress': float(cum_filled / max(target_qty, 1)),
                            'institution_child_count_so_far': int(idx),
                            'institution_recent_cancel_count': int(idx if has_active_before else 0),
                            'institution_recent_fill_qty': int(cum_filled),
                        }
                        row.update(state)
                        batch_rows.append(row)
                        cum_filled += int(child.filled_volume)
                        active_child = {
                            'order_id': child.order_id,
                            'qty': int(child.qty),
                            'remaining_qty': max(0, int(child.qty) - int(child.filled_volume)),
                            'price': float(child.price),
                            'create_dt': create_dt,
                            'finish_sec': finish_sec,
                        }

                    for blank_sec in _blank_sample_times(start_sec, end_sec, event_secs, step_sec=blank_interval_sec):
                        tick_snapshot = _tick_snap_at_sec_cached(tick_data, tick_times, blank_sec, tick_cache)
                        if tick_snapshot is None:
                            continue
                        obs_dt = sec_to_datetime(blank_sec, trading_date)
                        has_active = active_child is not None and active_child['finish_sec'] > blank_sec
                        recent_trades = _recent_trades_from_list(trade_times, trades_list or [], blank_sec, window_sec=30)
                        recent_orders = _recent_orders_from_list(order_times, orders_list, blank_sec, window_sec=60)
                        state = _build_state(
                            po, obs_dt, tick_snapshot, recent_trades, recent_orders,
                            target_qty, cum_filled, active_child if has_active else None,
                            trading_date, state_builder,
                        )
                        if state is None:
                            continue
                        batch_rows.append({
                            'trade_date': date_str,
                            'symbol': symbol,
                            'institution_parent_id': str(algo_inst_id),
                            'decision_ts': obs_dt,
                            'dataset_version': 'institution_action_distill_v1.3',
                            'sample_type': 'BLANK_INTERVAL',
                            'action_label': 'KEEP_EXISTING' if has_active else 'WAIT',
                            'inst_child_qty': 0,
                            'inst_child_qty_ratio_remaining': 0.0,
                            'inst_child_qty_ratio_depth1': 0.0,
                            'inst_child_qty_ratio_trade10s': 0.0,
                            'has_active_order': int(has_active),
                            'institution_parent_progress': float(cum_filled / max(target_qty, 1)),
                            'institution_child_count_so_far': int(len(parent_df)),
                            'institution_recent_cancel_count': 0,
                            'institution_recent_fill_qty': int(cum_filled),
                            **state,
                        })
                writer, total_rows = _flush_rows(batch_rows)
                del sym_df
            del batch_cache
        build_succeeded = True
    finally:
        try:
            hdb_file.close()
        except Exception:
            pass
        if writer is not None:
            writer.close()
        if build_succeeded and writer is not None and total_rows > 0:
            try:
                os.replace(temp_output_path, output_path)
            except PermissionError as exc:
                root, ext = os.path.splitext(output_path)
                fallback_output_path = f"{root}_{datetime.now().strftime('%Y%m%d_%H%M%S')}{ext}"
                logger.warning(
                    'Primary institution dataset output is locked: %s; '
                    'writing fallback file instead: %s',
                    output_path,
                    fallback_output_path,
                )
                try:
                    os.replace(temp_output_path, fallback_output_path)
                    output_path = fallback_output_path
                except PermissionError:
                    raise PermissionError(
                        f'Failed to replace output file {output_path}; '
                        'close any process holding the parquet and retry.'
                    ) from exc
        elif os.path.exists(temp_output_path):
            os.remove(temp_output_path)

    if total_rows > 0:
        print(f'[{date_str}] Wrote {total_rows} rows to {output_path}')
    else:
        if os.path.exists(temp_output_path):
            os.remove(temp_output_path)
        print(f'[{date_str}] No rows generated')
    return output_path


def main() -> None:
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
    parser = argparse.ArgumentParser(description='Build institution action distillation dataset')
    parser.add_argument('--dates', required=True, help='Comma-separated dates YYYYMMDD')
    parser.add_argument('--workers', type=int, default=1)
    parser.add_argument('--output', default='training/datasets/institution_action_distill_{date}.parquet')
    parser.add_argument('--symbol-batch-size', type=int, default=5)
    parser.add_argument('--max-parents', type=int, default=None)
    parser.add_argument('--blank-interval-sec', type=float, default=60.0)
    args = parser.parse_args()

    dates = [d.strip() for d in args.dates.split(',') if d.strip()]
    output_tpl = args.output if os.path.isabs(args.output) else os.path.join(_BASE, args.output)
    if args.workers > 1 and len(dates) > 1:
        with ProcessPoolExecutor(max_workers=args.workers) as ex:
            futs = {
                ex.submit(build_date, d, output_tpl, args.symbol_batch_size, args.max_parents, args.blank_interval_sec): d
                for d in dates
            }
            for fut in as_completed(futs):
                fut.result()
    else:
        for d in dates:
            build_date(d, output_tpl, args.symbol_batch_size, args.max_parents, args.blank_interval_sec)


if __name__ == '__main__':
    main()
