"""
Analyze trigger-fire to chosen-action penetration for v1.4 repair flows.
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
    return [row for row in rows if row.get('log_type') is None]


def _mean(values: list[float]) -> float:
    return round(sum(values) / max(len(values), 1), 6)


def main() -> None:
    parser = argparse.ArgumentParser(description='Analyze trigger penetration')
    parser.add_argument('--results-dir', default=os.path.join(_BASE, 'results', 'v1.4'))
    parser.add_argument('--dates', required=True, help='Comma-separated YYYYMMDD dates')
    parser.add_argument('--baseline-results-dir', default=os.path.join(_BASE, 'results', 'v1.3_stoploss'))
    parser.add_argument('--orders-tag', default='', help='Tagged results suffix for target results')
    parser.add_argument('--baseline-orders-tag', default='', help='Tagged results suffix for baseline results')
    args = parser.parse_args()

    results_dir = args.results_dir if os.path.isabs(args.results_dir) else os.path.join(_BASE, args.results_dir)
    baseline_results_dir = (
        args.baseline_results_dir
        if os.path.isabs(args.baseline_results_dir)
        else os.path.join(_BASE, args.baseline_results_dir)
    )
    dates = _parse_dates(args.dates)

    rows = _load_rows(results_dir, dates, orders_tag=args.orders_tag)
    baseline_rows = _load_rows(baseline_results_dir, dates, orders_tag=args.baseline_orders_tag)

    reprice_trigger_rows = [row for row in rows if int(row.get('reprice_trigger_flag', 0)) == 1]
    cross_trigger_rows = [row for row in rows if int(row.get('cross_trigger_flag', 0)) == 1]

    payload = {
        'dates': dates,
        'results_dir': results_dir,
        'baseline_results_dir': baseline_results_dir,
        'reprice_trigger_count': len(reprice_trigger_rows),
        'cross_trigger_count': len(cross_trigger_rows),
        'reprice_trigger_to_chosen_rate': round(
            sum(1 for row in reprice_trigger_rows if row.get('chosen_action') == 'CANCEL_AND_REPRICE_PASSIVE')
            / max(len(reprice_trigger_rows), 1),
            4,
        ),
        'cross_trigger_to_chosen_rate': round(
            sum(1 for row in cross_trigger_rows if row.get('chosen_action') == 'CANCEL_AND_CROSS')
            / max(len(cross_trigger_rows), 1),
            4,
        ),
        'chosen_counts_v14': dict(Counter(row.get('chosen_action') or 'NONE' for row in rows)),
        'chosen_counts_v13': dict(Counter(row.get('chosen_action') or 'NONE' for row in baseline_rows)),
        'trigger_active_score_decomposition': {
            'mean_mode_bonus_when_reprice_triggered': _mean(
                [float(row.get('mode_bonus', 0.0)) for row in reprice_trigger_rows]
            ),
            'mean_trigger_bonus_when_reprice_triggered': _mean(
                [float(row.get('trigger_bonus', 0.0)) for row in reprice_trigger_rows]
            ),
            'mean_mode_bonus_when_cross_triggered': _mean(
                [float(row.get('mode_bonus', 0.0)) for row in cross_trigger_rows]
            ),
            'mean_trigger_bonus_when_cross_triggered': _mean(
                [float(row.get('trigger_bonus', 0.0)) for row in cross_trigger_rows]
            ),
        },
    }

    suffix = f'_{args.orders_tag}' if args.orders_tag else ''
    out = os.path.join(results_dir, f'analyze_trigger_penetration{suffix}_{"_".join(dates)}.json')
    with open(out, 'w', encoding='utf-8') as fh:
        json.dump(payload, fh, indent=2, ensure_ascii=False)
    print(json.dumps(payload, indent=2, ensure_ascii=False))


if __name__ == '__main__':
    main()
