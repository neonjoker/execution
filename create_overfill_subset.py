"""
Find overfilled parent orders (completion > 1.0) across all dates and
create config/parent_orders_overfill_{date}.yaml subset files.

Usage:
    python create_overfill_subset.py --dates 20251215,...,20251231
"""

import os
import sys
import yaml
import argparse

BASE_DIR = os.path.dirname(os.path.realpath(__file__))
OPT_CFG  = os.path.join(BASE_DIR, '..', 'optimal_execution', 'config')
OUT_DIR  = os.path.join(BASE_DIR, 'config')

ALL_DATES = [
    '20251215', '20251216', '20251217', '20251218', '20251219',
    '20251222', '20251223', '20251224', '20251225', '20251226',
    '20251229', '20251230', '20251231',
]


def load_results(date_str):
    path = os.path.join(OUT_DIR, f'results_{date_str}.yaml')
    if not os.path.exists(path):
        return []
    with open(path, encoding='utf-8') as f:
        data = yaml.safe_load(f) or {}
    return data.get('results', [])


def load_parent_orders(date_str):
    local = os.path.join(OUT_DIR, f'parent_orders_{date_str}.yaml')
    opt   = os.path.join(OPT_CFG, f'parent_orders_{date_str}.yaml')
    path  = local if os.path.exists(local) else opt
    if not os.path.exists(path):
        return None, []
    with open(path, encoding='utf-8') as f:
        data = yaml.safe_load(f) or {}
    return path, data.get('parent_orders', [])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--dates', type=str, default=','.join(ALL_DATES))
    args = parser.parse_args()
    dates = [d.strip() for d in args.dates.split(',') if d.strip()]

    total_overfill = 0

    for date_str in dates:
        results = load_results(date_str)
        if not results:
            print(f"[{date_str}] No results found, skipping")
            continue

        # Find order_ids with completion > 1.0
        overfilled_ids = {
            r['order_id'] for r in results
            if r.get('completion', 0) > 1.0
        }

        if not overfilled_ids:
            print(f"[{date_str}] No overfilled orders")
            continue

        print(f"[{date_str}] Overfilled: {len(overfilled_ids)} orders")
        total_overfill += len(overfilled_ids)

        # Load parent orders and filter to overfilled
        src_path, po_list = load_parent_orders(date_str)
        if not po_list:
            print(f"[{date_str}] WARNING: parent orders not found at {src_path}")
            continue

        # Build order_id from parent order entries (same logic as strategy)
        filtered = []
        for row in po_list:
            symbol = row['symbol']
            side   = int(row['side'])
            oid    = row.get('order_id', f"{symbol}_{side}_{row['start_time']}")
            if oid in overfilled_ids:
                filtered.append(row)

        if not filtered:
            print(f"[{date_str}] WARNING: could not match any overfilled orders to parent_orders")
            continue

        out_path = os.path.join(OUT_DIR, f'parent_orders_overfill_{date_str}.yaml')
        with open(out_path, 'w', encoding='utf-8') as f:
            yaml.dump({
                'date':          date_str,
                'source':        'overfill_subset',
                'parent_orders': filtered,
            }, f, default_flow_style=False, allow_unicode=True)
        print(f"[{date_str}] Written {len(filtered)} orders -> {out_path}")

    print(f"\nTotal overfilled orders across all dates: {total_overfill}")


if __name__ == '__main__':
    main()
