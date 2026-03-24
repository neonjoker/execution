"""
Post-backtest decision log validation.

Usage:
    python training/validate_decision_log.py --date 20251219

Validates:
  - Every record has chosen_action
  - Every candidate dict has fill_hat, drift_hat, cost_hat_bp, total_score, blocked
  - Records with urgency_score > high_threshold have PASSIVE_BEST marked blocked: true
  - Prints summary statistics (action distribution, mean scores, block rates)

Exits 0 on success, 1 on failure.
"""

import sys
import os
import argparse
import json

import pandas as pd
import yaml

_BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load_config() -> dict:
    yaml_path = os.path.join(_BASE, 'config', 'strategy.yaml')
    with open(yaml_path, encoding='utf-8') as f:
        cfg = yaml.safe_load(f)
    return cfg.get('adaptive', {})


def validate_decision_log(date: str) -> bool:
    log_path = os.path.join(_BASE, 'results', 'v1.1', f'decision_log_{date}.jsonl')
    if not os.path.exists(log_path):
        print(f"[FAIL] Decision log not found: {log_path}")
        return False

    records = []
    with open(log_path, encoding='utf-8') as fh:
        for i, line in enumerate(fh):
            line = line.strip()
            if not line:
                continue
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError as e:
                print(f"[FAIL] JSON parse error at line {i+1}: {e}")
                return False

    if not records:
        print(f"[FAIL] Decision log is empty: {log_path}")
        return False

    print(f"[OK] Loaded {len(records)} decision log records")

    adap_cfg = load_config()
    high_threshold = float(adap_cfg.get('urgency_high_threshold', 1.5))

    errors = []
    candidate_rows = []
    action_counts: dict[str, int] = {}
    blocked_counts: dict[str, int] = {}
    total_counts:   dict[str, int] = {}

    required_candidate_fields = {'fill_hat', 'drift_hat', 'cost_hat_bp', 'total_score', 'blocked'}

    for i, rec in enumerate(records):
        # Every record must have chosen_action
        if 'chosen_action' not in rec:
            errors.append(f"Record {i}: missing 'chosen_action'")

        chosen = rec.get('chosen_action')
        if chosen:
            action_counts[chosen] = action_counts.get(chosen, 0) + 1

        state_summary = rec.get('state_summary', {})
        urgency_score = float(state_summary.get('urgency_score', 0.0))

        candidates = rec.get('candidates', [])
        for ci, cand in enumerate(candidates):
            # Every candidate must have required fields
            missing = required_candidate_fields - set(cand.keys())
            if missing:
                errors.append(f"Record {i} candidate {ci}: missing fields {missing}")

            atype = cand.get('action')
            if atype:
                total_counts[atype]   = total_counts.get(atype, 0) + 1
                if cand.get('blocked', False):
                    blocked_counts[atype] = blocked_counts.get(atype, 0) + 1

            # High-urgency check: PASSIVE_BEST must be blocked
            if (urgency_score > high_threshold
                    and atype == 'PASSIVE_BEST'
                    and not cand.get('blocked', False)):
                errors.append(
                    f"Record {i}: urgency_score={urgency_score:.3f} > {high_threshold} "
                    f"but PASSIVE_BEST is not blocked"
                )

            row = {'record_idx': i, 'action': atype}
            row.update({k: cand.get(k) for k in required_candidate_fields})
            row['urgency_score'] = urgency_score
            candidate_rows.append(row)

    if errors:
        for err in errors[:20]:
            print(f"[FAIL] {err}")
        if len(errors) > 20:
            print(f"  ... and {len(errors) - 20} more errors")
        return False

    # ── Summary statistics ────────────────────────────────────────────────────
    print("\n--- Action Distribution (chosen_action) ---")
    total_chosen = sum(action_counts.values())
    for a, c in sorted(action_counts.items()):
        print(f"  {a:<22}: {c:>6} ({c/max(total_chosen,1):.1%})")

    if candidate_rows:
        df = pd.DataFrame(candidate_rows)

        print("\n--- Mean total_score by action ---")
        if 'total_score' in df.columns and 'action' in df.columns:
            mean_scores = df.groupby('action')['total_score'].mean().sort_values(ascending=False)
            print(mean_scores.to_string())

        print("\n--- Block rates ---")
        for atype in sorted(total_counts.keys()):
            tot  = total_counts.get(atype, 0)
            blk  = blocked_counts.get(atype, 0)
            rate = blk / max(tot, 1)
            print(f"  {atype:<22}: blocked={blk}/{tot} ({rate:.1%})")

    print("\n[PASS] Decision log validation passed.")
    return True


def main():
    parser = argparse.ArgumentParser(description='Validate adaptive decision log')
    parser.add_argument('--date', required=True, help='Trading date YYYYMMDD')
    args = parser.parse_args()

    ok = validate_decision_log(args.date)
    sys.exit(0 if ok else 1)


if __name__ == '__main__':
    main()
