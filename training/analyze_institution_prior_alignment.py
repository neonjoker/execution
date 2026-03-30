"""
Analyze institution prior availability and alignment.
"""

from __future__ import annotations

import argparse
import json
import os

_BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main() -> None:
    parser = argparse.ArgumentParser(description='Analyze institution prior alignment')
    parser.add_argument('--date', required=True)
    parser.add_argument('--results-dir', default=os.path.join(_BASE, 'results', 'v1.3'))
    args = parser.parse_args()

    results_dir = args.results_dir if os.path.isabs(args.results_dir) else os.path.join(_BASE, args.results_dir)
    path = os.path.join(results_dir, f'decision_log_{args.date}.jsonl')
    rows = [json.loads(line) for line in open(path, encoding='utf-8') if line.strip()]
    prior_rows = [r for r in rows if isinstance(r.get('institution_action_prior'), dict)]
    top1 = 0
    top3 = 0
    chosen_rows = 0
    for row in prior_rows:
        prior = row.get('institution_action_prior', {})
        chosen = row.get('chosen_action')
        if not chosen or not prior:
            continue
        chosen_rows += 1
        ranked = sorted(prior.items(), key=lambda kv: kv[1], reverse=True)
        if ranked and ranked[0][0] == chosen:
            top1 += 1
        if chosen in {name for name, _ in ranked[:3]}:
            top3 += 1
    payload = {
        'date': args.date,
        'rows_with_prior': len(prior_rows),
        'rows_with_choice': chosen_rows,
        'top1_alignment': round(top1 / max(chosen_rows, 1), 4),
        'top3_alignment': round(top3 / max(chosen_rows, 1), 4),
    }
    out = os.path.join(results_dir, f'analyze_institution_prior_alignment_{args.date}.json')
    with open(out, 'w', encoding='utf-8') as fh:
        json.dump(payload, fh, indent=2, ensure_ascii=False)
    print(json.dumps(payload, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
