"""
Multi-day parallel backtest runner for twap_strategy.py.

Usage:
    # Single date
    python run_backtest.py --dates 20251219

    # All 13 Dec-2025 trading days, 4 parallel workers
    python run_backtest.py --workers 4 --dates 20251215,20251216,20251217,20251218,20251219,20251222,20251223,20251224,20251225,20251226,20251229,20251230,20251231

    # Followed by evaluation
    python eval.py --dates 20251215,...,20251231 --tca
"""

import os
import sys
import subprocess
import argparse
import concurrent.futures
import uuid
from datetime import datetime

BASE_DIR    = os.path.dirname(os.path.realpath(__file__))
PYTHON_EXE  = os.path.join(BASE_DIR, '..', 'optimal_execution', '.venv',
                            'Scripts', 'python.exe')
STRATEGY_PY = os.path.join(BASE_DIR, 'twap_strategy.py')

ALL_DATES = [
    '20251215', '20251216', '20251217', '20251218', '20251219',
    '20251222', '20251223', '20251224', '20251225', '20251226',
    '20251229', '20251230', '20251231',
]


# Global config for worker function (avoids pickle issues with nested functions)
_worker_config = {
    'orders_tag': '',
    'monitor_run_id': '',
    'monitor_server_url': '',
    'sorted_dates': [],
}


def _run_worker(date_str: str) -> tuple:
    """Module-level worker function for ProcessPoolExecutor (pickle-safe)."""
    wi = _worker_config['sorted_dates'].index(date_str) if date_str in _worker_config['sorted_dates'] else 0
    return run_date(
        date_str,
        orders_tag=_worker_config['orders_tag'],
        monitor_run_id=_worker_config['monitor_run_id'],
        monitor_server_url=_worker_config['monitor_server_url'],
        worker_index=wi,
    )


def run_date(date_str: str, orders_tag: str = '',
             monitor_run_id: str = '', monitor_server_url: str = '',
             worker_index: int = 0) -> tuple:
    """Run strategy for a single date in a subprocess. Returns (date, ok, output)."""
    print(f"[Runner] Starting {date_str} ...")
    t0 = datetime.now()
    cmd = [PYTHON_EXE, STRATEGY_PY, '--date', date_str]
    if orders_tag:
        cmd += ['--orders-tag', orders_tag]
    # Build env with monitoring context injected (backward-compatible: no-op if absent)
    env = os.environ.copy()
    if monitor_server_url:
        env['MONITOR_SERVER_URL']   = monitor_server_url
        env['MONITOR_RUN_ID']       = monitor_run_id
        env['MONITOR_WORKER_INDEX'] = str(worker_index)
    try:
        result = subprocess.run(
            cmd,
            cwd=BASE_DIR,
            env=env,
            capture_output=True,
            text=True,
            encoding='utf-8',
            errors='replace',
            timeout=7200,  # 2 hour max per date
        )
        elapsed = (datetime.now() - t0).total_seconds()
        ok = result.returncode == 0
        status = 'OK' if ok else f'FAILED(rc={result.returncode})'
        print(f"[Runner] {date_str} {status} in {elapsed:.0f}s")
        if not ok:
            # Print last 30 lines of stderr for diagnosis
            lines = (result.stderr or '').strip().splitlines()
            for line in lines[-30:]:
                print(f"  [{date_str}] {line}")
        return date_str, ok, result.stdout + result.stderr
    except subprocess.TimeoutExpired:
        print(f"[Runner] {date_str} TIMEOUT after 2h")
        return date_str, False, 'timeout'
    except Exception as e:
        print(f"[Runner] {date_str} ERROR: {e}")
        return date_str, False, str(e)


def main():
    parser = argparse.ArgumentParser(description='Multi-day TWAP backtest runner')
    parser.add_argument('--dates', type=str,
                        default=','.join(ALL_DATES),
                        help='Comma-separated dates YYYYMMDD (default: all 13 Dec-2025 dates)')
    parser.add_argument('--workers', type=int, default=2,
                        help='Parallel worker processes (default: 2)')
    parser.add_argument('--orders-tag', type=str, default='',
                        help='Load parent_orders_{tag}_{date}.yaml instead of default')
    args = parser.parse_args()

    dates = [d.strip() for d in args.dates.split(',') if d.strip()]
    workers = min(args.workers, len(dates))
    sorted_dates = sorted(dates)

    # Monitoring context — backward-compatible: no-op if MONITOR_SERVER_URL not set
    monitor_server_url = os.environ.get('MONITOR_SERVER_URL', '').strip()
    monitor_run_id = f"run_{uuid.uuid4().hex[:8]}" if monitor_server_url else ''

    print(f"[Runner] Running {len(dates)} dates with {workers} workers")
    print(f"[Runner] Dates: {dates}")
    print(f"[Runner] Strategy: {STRATEGY_PY}")
    print(f"[Runner] Python:   {PYTHON_EXE}")
    if args.orders_tag:
        print(f"[Runner] Orders tag: {args.orders_tag}")
    if monitor_server_url:
        print(f"[Runner] Monitor: {monitor_server_url} run={monitor_run_id}")
    print()

    # Set global config for worker function (avoids pickle issues)
    _worker_config['orders_tag'] = args.orders_tag
    _worker_config['monitor_run_id'] = monitor_run_id
    _worker_config['monitor_server_url'] = monitor_server_url
    _worker_config['sorted_dates'] = sorted_dates

    t0 = datetime.now()
    successes = []
    failures  = []

    if workers == 1:
        # Sequential (easier to read output)
        for date in dates:
            d, ok, _ = _run_worker(date)
            (successes if ok else failures).append(d)
    else:
        with concurrent.futures.ProcessPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(_run_worker, d): d for d in dates}
            for fut in concurrent.futures.as_completed(futures):
                d, ok, _ = fut.result()
                (successes if ok else failures).append(d)

    elapsed = (datetime.now() - t0).total_seconds()
    print(f"\n[Runner] Done in {elapsed:.0f}s")
    print(f"[Runner] Success ({len(successes)}): {sorted(successes)}")
    if failures:
        print(f"[Runner] Failed  ({len(failures)}): {sorted(failures)}")

    # Print eval hint
    done_dates = ','.join(sorted(successes))
    if done_dates:
        print(f"\nTo evaluate results:")
        print(f"  python eval.py --dates {done_dates} --tca")


if __name__ == '__main__':
    main()
