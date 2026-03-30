"""
Analyze stale-order slices and reprice/cross trigger activation from v1.3 decision logs.
"""

from __future__ import annotations

import argparse
import json
import os
from collections import Counter

import pandas as pd

_BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main() -> None:
    parser = argparse.ArgumentParser(description='Analyze stale-order behavior')
    parser.add_argument('--date', required=True)
    parser.add_argument('--results-dir', default=os.path.join(_BASE, 'results', 'v1.3'))
    args = parser.parse_args()

    results_dir = args.results_dir if os.path.isabs(args.results_dir) else os.path.join(_BASE, args.results_dir)
    path = os.path.join(results_dir, f'decision_log_{args.date}.jsonl')
    rows = [json.loads(line) for line in open(path, encoding='utf-8') if line.strip()]
    stale_rows = [
        r for r in rows
        if float(r.get('state_summary', {}).get('active_order_stale_score', 0.0)) >= 0.5
        or int(r.get('state_summary', {}).get('high_pressure_flag', 0)) == 1
    ]
    payload = {
        'date': args.date,
        'total_rows': len(rows),
        'stale_rows': len(stale_rows),
        'chosen_action_counts': dict(Counter(r.get('chosen_action') or 'NONE' for r in stale_rows)),
        'reprice_trigger_rate': round(sum(int(r.get('reprice_trigger_flag', 0)) for r in stale_rows) / max(len(stale_rows), 1), 4),
        'cross_trigger_rate': round(sum(int(r.get('cross_trigger_flag', 0)) for r in stale_rows) / max(len(stale_rows), 1), 4),
        'blocked_reasons': dict(Counter((r.get('blocked_reprice_reason') or r.get('blocked_cross_reason') or 'NONE') for r in stale_rows)),
    }
    out = os.path.join(results_dir, f'analyze_stale_orders_{args.date}.json')
    with open(out, 'w', encoding='utf-8') as fh:
        json.dump(payload, fh, indent=2, ensure_ascii=False)
    print(json.dumps(payload, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
