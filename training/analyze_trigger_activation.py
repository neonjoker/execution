"""
Aggregate trigger and escalation behavior from decision logs.
"""

from __future__ import annotations

import argparse
import json
import os
from collections import Counter

_BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main() -> None:
    parser = argparse.ArgumentParser(description='Analyze trigger activation')
    parser.add_argument('--date', required=True)
    parser.add_argument('--results-dir', default=os.path.join(_BASE, 'results', 'v1.3'))
    args = parser.parse_args()

    results_dir = args.results_dir if os.path.isabs(args.results_dir) else os.path.join(_BASE, args.results_dir)
    path = os.path.join(results_dir, f'decision_log_{args.date}.jsonl')
    rows = [json.loads(line) for line in open(path, encoding='utf-8') if line.strip()]
    payload = {
        'date': args.date,
        'total_rows': len(rows),
        'execution_modes': dict(Counter(r.get('execution_mode', 'UNKNOWN') for r in rows)),
        'chosen_actions': dict(Counter(r.get('chosen_action') or 'NONE' for r in rows)),
        'reprice_trigger_count': int(sum(int(r.get('reprice_trigger_flag', 0)) for r in rows)),
        'cross_trigger_count': int(sum(int(r.get('cross_trigger_flag', 0)) for r in rows)),
        'blocked_reprice_count': int(sum(1 for r in rows if r.get('blocked_reprice_reason'))),
        'blocked_cross_count': int(sum(1 for r in rows if r.get('blocked_cross_reason'))),
    }
    out = os.path.join(results_dir, f'analyze_trigger_activation_{args.date}.json')
    with open(out, 'w', encoding='utf-8') as fh:
        json.dump(payload, fh, indent=2, ensure_ascii=False)
    print(json.dumps(payload, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
