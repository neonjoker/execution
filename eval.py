"""
Evaluation script for TWAP strategy results.

Reads config/results_{date}.yaml from this directory and compares against:
  - TWAP/VWAP benchmarks (computed inside strategy during backtest)
  - TCA real institutional VWAPs (from optimal_execution/config/tca_benchmarks_{date}.yaml)

Usage:
    python eval.py --date 20251219
    python eval.py --dates 20251215,20251216,...,20251231
    python eval.py --dates 20251215,...,20251231 --tca
"""

import os
import sys
import yaml
import argparse
import numpy as np
from typing import List, Dict

BASE_DIR     = os.path.dirname(os.path.realpath(__file__))
OPT_CFG_DIR  = os.path.join(BASE_DIR, '..', 'optimal_execution', 'config')
FULL_COMPLETION = 1.0


def _results_dir(version: str) -> str:
    return os.path.join(BASE_DIR, 'results', version)


def load_results(date_str: str, tag: str = '', version: str = '') -> List[dict]:
    suffix = f'_{tag}' if tag else ''
    filename = f'results{suffix}_{date_str}.yaml'
    # Versioned dir takes priority; fall back to legacy config/
    candidates = []
    if version:
        candidates.append(os.path.join(_results_dir(version), filename))
    candidates.append(os.path.join(BASE_DIR, 'config', filename))
    path = next((p for p in candidates if os.path.exists(p)), None)
    if path is None:
        print(f"[Eval] Results not found: {filename}")
        return []
    with open(path, encoding='utf-8') as f:
        data = yaml.safe_load(f)
    return data.get('results', [])


def load_tca_benchmarks(date_str: str, version: str = '', tag: str = '') -> Dict[str, dict]:
    filename = f'tca_benchmarks_{date_str}.yaml'
    tagged_filename = f'tca_benchmarks_{tag}_{date_str}.yaml' if tag else ''
    # Lookup: versioned dir → local config → optimal_execution config
    candidates = []
    if version:
        if tagged_filename:
            candidates.append(os.path.join(_results_dir(version), tagged_filename))
        candidates.append(os.path.join(_results_dir(version), filename))
    if tagged_filename:
        candidates.append(os.path.join(BASE_DIR, 'config', tagged_filename))
    candidates.append(os.path.join(BASE_DIR, 'config', filename))
    if tagged_filename:
        candidates.append(os.path.join(OPT_CFG_DIR, tagged_filename))
    candidates.append(os.path.join(OPT_CFG_DIR, filename))
    path = next((p for p in candidates if os.path.exists(p)), None)
    if path is None:
        print(f"[Eval] TCA benchmarks not found: {tagged_filename or filename}")
        return {}
    with open(path, encoding='utf-8') as f:
        return yaml.safe_load(f) or {}


def _is_fully_completed(result: dict) -> bool:
    completion = result.get('completion', 0)
    return bool(np.isclose(completion, FULL_COMPLETION) or completion >= FULL_COMPLETION)


def _fully_completed_results(results: List[dict]) -> List[dict]:
    return [r for r in results if _is_fully_completed(r)]


def evaluate(results: List[dict], label: str = '') -> dict:
    """Print TWAP/VWAP saving metrics. Returns metrics dict."""
    if not results:
        print(f"[Eval] No results{' for ' + label if label else ''}")
        return {}

    completed = _fully_completed_results(results)
    if not completed:
        print("[Eval] No fully completed orders (completion=100%)")
        return {}

    twap_s = [r['twap_saving_bp'] for r in completed]
    vwap_s = [r['vwap_saving_bp'] for r in completed]
    comps  = [r['completion'] for r in completed]

    buy_r  = [r for r in completed if r['side'] == 'BUY']
    sell_r = [r for r in completed if r['side'] == 'SELL']

    beat_twap = sum(1 for r in completed if r['twap_saving_bp'] > 5)
    beat_vwap = sum(1 for r in completed if r['vwap_saving_bp'] > 5)

    title = f" {label} " if label else " Evaluation "
    print(f"\n{'=' * 70}")
    print(f"{title:=^70}")
    print(f"{'=' * 70}")
    print(f"Total orders: {len(results)}  "
          f"Fully completed (100%): {len(completed)} "
          f"(buy={len(buy_r)}, sell={len(sell_r)})")
    print(f"Avg completion: {np.mean(comps):.1%}")
    print(f"\nAGGREGATE ({len(completed)} orders):")
    print(f"  TWAP saving (BP): mean={np.mean(twap_s):+.2f}  "
          f"median={np.median(twap_s):+.2f}  std={np.std(twap_s):.2f}")
    print(f"  VWAP saving (BP): mean={np.mean(vwap_s):+.2f}  "
          f"median={np.median(vwap_s):+.2f}  std={np.std(vwap_s):.2f}")
    print(f"  Beat TWAP 5BP: {beat_twap}/{len(completed)} ({beat_twap/len(completed):.1%})")
    print(f"  Beat VWAP 5BP: {beat_vwap}/{len(completed)} ({beat_vwap/len(completed):.1%})")

    for side_name, side_r in [('BUY', buy_r), ('SELL', sell_r)]:
        if side_r:
            t = [r['twap_saving_bp'] for r in side_r]
            v = [r['vwap_saving_bp'] for r in side_r]
            bt = sum(1 for r in side_r if r['twap_saving_bp'] > 5)
            print(f"\n  {side_name} ({len(side_r)} orders):")
            print(f"    TWAP saving: mean={np.mean(t):+.2f}  median={np.median(t):+.2f}")
            print(f"    VWAP saving: mean={np.mean(v):+.2f}  median={np.median(v):+.2f}")
            print(f"    Beat TWAP 5BP: {bt}/{len(side_r)} ({bt/len(side_r):.1%})")

    return {
        'n_orders': len(results),
        'n_completed': len(completed),
        'n_buy': len(buy_r),
        'n_sell': len(sell_r),
        'avg_completion': float(np.mean(comps)),
        'twap_mean': float(np.mean(twap_s)),
        'twap_median': float(np.median(twap_s)),
        'vwap_mean': float(np.mean(vwap_s)),
        'vwap_median': float(np.median(vwap_s)),
        'beat_twap_5bp_rate': beat_twap / len(completed),
    }


def compare_tca(results: List[dict], date_str: str, version: str = '', tag: str = '') -> dict:
    """Compare strategy VWAP against real institutional VWAP from TCA data."""
    tca = load_tca_benchmarks(date_str, version=version, tag=tag)
    if not tca:
        return {}

    completed = _fully_completed_results(results)
    comparisons = []
    for r in completed:
        bench = tca.get(r['order_id'])
        if bench is None:
            continue
        real_vwap  = bench.get('real_vwap_yuan', 0)
        strat_vwap = r.get('exec_vwap', 0)
        if real_vwap <= 0 or strat_vwap <= 0:
            continue
        if r['side'] == 'BUY':
            tca_saving = (1.0 - strat_vwap / real_vwap) * 10000
        else:
            tca_saving = (strat_vwap / real_vwap - 1.0) * 10000
        comparisons.append({
            'order_id':    r['order_id'],
            'side':        r['side'],
            'tca_saving':  tca_saving,
            'strat_vwap':  strat_vwap,
            'real_vwap':   real_vwap,
            'completion':  r['completion'],
        })

    if not comparisons:
        print("[TCA] No matching orders found")
        return {}

    savings   = [c['tca_saving'] for c in comparisons]
    beat_count = sum(1 for s in savings if s > 0)
    buy_c  = [c for c in comparisons if c['side'] == 'BUY']
    sell_c = [c for c in comparisons if c['side'] == 'SELL']

    print(f"\n{'TCA Comparison':=^70}")
    print(f"Matched: {len(comparisons)}  "
          f"Beat institution: {beat_count}/{len(comparisons)} "
          f"({beat_count/len(comparisons):.1%})")
    print(f"TCA saving (BP): mean={np.mean(savings):+.2f}  "
          f"median={np.median(savings):+.2f}  std={np.std(savings):.2f}")

    for side_name, side_c in [('BUY', buy_c), ('SELL', sell_c)]:
        if side_c:
            s = [c['tca_saving'] for c in side_c]
            beat = sum(1 for x in s if x > 0)
            print(f"  {side_name} ({len(side_c)}): "
                  f"mean={np.mean(s):+.2f}  median={np.median(s):+.2f}  "
                  f"beat={beat}/{len(side_c)} ({beat/len(side_c):.1%})")

    return {
        'n_matched': len(comparisons),
        'beat_count': beat_count,
        'beat_rate': beat_count / len(comparisons),
        'tca_mean_bp': float(np.mean(savings)),
        'tca_median_bp': float(np.median(savings)),
    }


def main():
    parser = argparse.ArgumentParser(description='Evaluate TWAP strategy results')
    parser.add_argument('--date',  type=str, default=None, help='Single date YYYYMMDD')
    parser.add_argument('--dates', type=str, default=None,
                        help='Comma-separated dates YYYYMMDD')
    parser.add_argument('--tca', action='store_true',
                        help='Include TCA (vs institution) comparison')
    parser.add_argument('--version', type=str, default='',
                        help='Results version subdirectory (e.g. v1.0)')
    parser.add_argument('--tag', type=str, default='',
                        help='Results file tag (e.g. overfill)')
    args = parser.parse_args()

    version = args.version
    tag     = args.tag

    # Resolve date list
    if args.dates:
        dates = [d.strip() for d in args.dates.split(',') if d.strip()]
    elif args.date:
        dates = [args.date]
    else:
        print("Specify --date or --dates")
        sys.exit(1)

    if len(dates) == 1:
        # Single date
        date = dates[0]
        results = load_results(date, tag=tag, version=version)
        if results:
            evaluate(results, label=date)
            if args.tca:
                compare_tca(results, date, version=version, tag=tag)
    else:
        # Multi-date: aggregate all results
        all_results = []
        per_date_metrics = []
        for date in dates:
            r = load_results(date, tag=tag, version=version)
            if r:
                all_results.extend(r)
                m = evaluate(r, label=date)
                if m:
                    m['date'] = date
                    per_date_metrics.append(m)

        if all_results:
            print(f"\n{'=' * 70}")
            print(f"{'AGGREGATE (' + str(len(dates)) + ' DATES)':=^70}")
            evaluate(all_results, label=f"All {len(dates)} dates")

            if args.tca:
                # TCA comparison: need per-date benchmarks
                all_tca = []
                for date in dates:
                    r = load_results(date, tag=tag, version=version)
                    if r:
                        tca = load_tca_benchmarks(date, version=version, tag=tag)
                        if tca:
                            completed = _fully_completed_results(r)
                            for item in completed:
                                bench = tca.get(item['order_id'])
                                if bench is None:
                                    continue
                                real_vwap  = bench.get('real_vwap_yuan', 0)
                                strat_vwap = item.get('exec_vwap', 0)
                                if real_vwap <= 0 or strat_vwap <= 0:
                                    continue
                                if item['side'] == 'BUY':
                                    tca_saving = (1.0 - strat_vwap / real_vwap) * 10000
                                else:
                                    tca_saving = (strat_vwap / real_vwap - 1.0) * 10000
                                all_tca.append({
                                    'side': item['side'],
                                    'tca_saving': tca_saving,
                                })

                if all_tca:
                    savings    = [c['tca_saving'] for c in all_tca]
                    beat_count = sum(1 for s in savings if s > 0)
                    buy_tca    = [c for c in all_tca if c['side'] == 'BUY']
                    sell_tca   = [c for c in all_tca if c['side'] == 'SELL']

                    print(f"\n{'TCA Comparison (All dates)':=^70}")
                    print(f"Matched: {len(all_tca)}  "
                          f"Beat institution: {beat_count}/{len(all_tca)} "
                          f"({beat_count/len(all_tca):.1%})")
                    print(f"TCA saving (BP): mean={np.mean(savings):+.2f}  "
                          f"median={np.median(savings):+.2f}  "
                          f"std={np.std(savings):.2f}")
                    for side_name, sc in [('BUY', buy_tca), ('SELL', sell_tca)]:
                        if sc:
                            s = [c['tca_saving'] for c in sc]
                            beat = sum(1 for x in s if x > 0)
                            print(f"  {side_name} ({len(sc)}): "
                                  f"mean={np.mean(s):+.2f}  "
                                  f"median={np.median(s):+.2f}  "
                                  f"beat={beat}/{len(sc)} ({beat/len(sc):.1%})")


if __name__ == '__main__':
    main()
