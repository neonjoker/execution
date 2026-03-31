"""
Analyze pending-reprice lifecycle completeness, drop reasons, and execution latency.
"""

from __future__ import annotations

import argparse
import json
import os
from collections import Counter

_BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _parse_dates(raw: str) -> list[str]:
    return [item.strip() for item in str(raw).split(',') if item.strip()]


def _load_rows(results_dir: str, dates: list[str], orders_tag: str = '') -> list[dict]:
    rows: list[dict] = []
    suffix = f'_{orders_tag}' if orders_tag else ''
    for date in dates:
        path = os.path.join(results_dir, f'decision_log{suffix}_{date}.jsonl')
        if not os.path.exists(path):
            continue
        with open(path, encoding='utf-8') as fh:
            rows.extend(
                json.loads(line)
                for line in fh
                if line.strip()
            )
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description='Analyze pending reprices')
    parser.add_argument('--results-dir', default=os.path.join(_BASE, 'results', 'v1.4'))
    parser.add_argument('--dates', required=True, help='Comma-separated YYYYMMDD dates')
    parser.add_argument('--orders-tag', default='', help='Tagged results suffix, e.g. smoke200')
    args = parser.parse_args()

    results_dir = args.results_dir if os.path.isabs(args.results_dir) else os.path.join(_BASE, args.results_dir)
    dates = _parse_dates(args.dates)
    rows = _load_rows(results_dir, dates, orders_tag=args.orders_tag)

    created = [row for row in rows if row.get('log_type') == 'pending_reprice_created']
    executed = [row for row in rows if row.get('log_type') == 'pending_reprice_executed']
    dropped = [row for row in rows if row.get('log_type') == 'pending_reprice_dropped']

    created_keys = {(row.get('parent_order_id'), row.get('cancel_cl_id')) for row in created}
    terminal_keys = {
        (row.get('parent_order_id'), row.get('cancel_cl_id'))
        for row in executed + dropped
    }

    latencies = [float(row.get('latency_ms', 0.0)) for row in executed]
    payload = {
        'dates': dates,
        'created_count': len(created),
        'executed_count': len(executed),
        'dropped_count': len(dropped),
        'lifecycle_complete_rate': round(
            len(created_keys & terminal_keys) / max(len(created_keys), 1),
            4,
        ),
        'drop_reason_counts': dict(Counter(row.get('drop_reason') or 'UNKNOWN' for row in dropped)),
        'latency_ms': {
            'mean': round(sum(latencies) / max(len(latencies), 1), 3),
            'max': round(max(latencies), 3) if latencies else 0.0,
            'min': round(min(latencies), 3) if latencies else 0.0,
        },
    }

    suffix = f'_{args.orders_tag}' if args.orders_tag else ''
    out = os.path.join(results_dir, f'analyze_pending_reprice{suffix}_{"_".join(dates)}.json')
    with open(out, 'w', encoding='utf-8') as fh:
        json.dump(payload, fh, indent=2, ensure_ascii=False)
    print(json.dumps(payload, indent=2, ensure_ascii=False))


if __name__ == '__main__':
    main()
