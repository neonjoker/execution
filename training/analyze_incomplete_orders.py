"""
Summarize lagging/incomplete parent orders using results and decision logs.
"""

from __future__ import annotations

import argparse
import json
import os
from collections import defaultdict

import yaml

_BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main() -> None:
    parser = argparse.ArgumentParser(description='Analyze incomplete orders')
    parser.add_argument('--date', required=True)
    parser.add_argument('--results-dir', default=os.path.join(_BASE, 'results', 'v1.3'))
    args = parser.parse_args()

    results_dir = args.results_dir if os.path.isabs(args.results_dir) else os.path.join(_BASE, args.results_dir)
    results_path = os.path.join(results_dir, f'results_{args.date}.yaml')
    log_path = os.path.join(results_dir, f'decision_log_{args.date}.jsonl')
    result_rows = yaml.safe_load(open(results_path, encoding='utf-8')).get('results', [])
    log_rows = [json.loads(line) for line in open(log_path, encoding='utf-8') if line.strip()]
    by_parent = defaultdict(list)
    for row in log_rows:
        by_parent[row.get('parent_order_id', '')].append(row)

    incomplete = []
    for row in result_rows:
        completion = float(row.get('completion', 0.0))
        if completion >= 1.0:
            continue
        oid = row.get('order_id', '')
        decisions = by_parent.get(oid, [])
        lag_rows = [r for r in decisions if r.get('execution_mode') == 'COMPLETION_REPAIR']
        incomplete.append({
            'parent_order_id': oid,
            'symbol': row.get('symbol'),
            'completion': completion,
            'filled_vol': int(row.get('filled_vol', 0)),
            'total_vol': int(row.get('total_vol', 0)),
            'repair_row_count': len(lag_rows),
            'first_repair_ts': lag_rows[0]['ts'] if lag_rows else None,
            'triggered_reprice_count': sum(int(r.get('reprice_trigger_flag', 0)) for r in decisions),
            'triggered_cross_count': sum(int(r.get('cross_trigger_flag', 0)) for r in decisions),
        })

    payload = {'date': args.date, 'incomplete_orders': incomplete, 'count': len(incomplete)}
    out = os.path.join(results_dir, f'analyze_incomplete_orders_{args.date}.json')
    with open(out, 'w', encoding='utf-8') as fh:
        json.dump(payload, fh, indent=2, ensure_ascii=False)
    print(json.dumps(payload, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
