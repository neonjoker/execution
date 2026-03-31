"""
Analyze institution prior contribution inside COMPLETION_REPAIR mode.
"""

from __future__ import annotations

import argparse
import json
import os
from collections import Counter, defaultdict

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
    parser = argparse.ArgumentParser(description='Analyze repair prior alignment')
    parser.add_argument('--results-dir', default=os.path.join(_BASE, 'results', 'v1.4'))
    parser.add_argument('--dates', required=True, help='Comma-separated YYYYMMDD dates')
    parser.add_argument('--orders-tag', default='', help='Tagged results suffix, e.g. smoke200')
    args = parser.parse_args()

    results_dir = args.results_dir if os.path.isabs(args.results_dir) else os.path.join(_BASE, args.results_dir)
    dates = _parse_dates(args.dates)
    rows = _load_rows(results_dir, dates, orders_tag=args.orders_tag)
    repair_rows = [
        row for row in rows
        if row.get('log_type') is None and row.get('execution_mode') == 'COMPLETION_REPAIR'
    ]

    action_bonus_sum = defaultdict(float)
    action_bonus_count = Counter()
    top_action_hits = 0
    non_zero_bonus_rows = 0

    for row in repair_rows:
        chosen = row.get('chosen_action') or 'NONE'
        bonus = float(row.get('institution_prior_bonus', 0.0))
        action_bonus_sum[chosen] += bonus
        action_bonus_count[chosen] += 1
        if bonus != 0.0:
            non_zero_bonus_rows += 1
        if row.get('institution_top_action') == row.get('chosen_action'):
            top_action_hits += 1

    payload = {
        'dates': dates,
        'repair_rows': len(repair_rows),
        'non_zero_prior_bonus_rate': round(non_zero_bonus_rows / max(len(repair_rows), 1), 4),
        'top_action_alignment_rate': round(top_action_hits / max(len(repair_rows), 1), 4),
        'chosen_action_counts': dict(Counter(row.get('chosen_action') or 'NONE' for row in repair_rows)),
        'mean_prior_bonus_by_action': {
            action: round(action_bonus_sum[action] / max(action_bonus_count[action], 1), 6)
            for action in sorted(action_bonus_count)
        },
    }

    suffix = f'_{args.orders_tag}' if args.orders_tag else ''
    out = os.path.join(results_dir, f'analyze_repair_prior{suffix}_{"_".join(dates)}.json')
    with open(out, 'w', encoding='utf-8') as fh:
        json.dump(payload, fh, indent=2, ensure_ascii=False)
    print(json.dumps(payload, indent=2, ensure_ascii=False))


if __name__ == '__main__':
    main()
