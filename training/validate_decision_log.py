"""
Post-backtest decision log validation (v1.2).

Usage:
    python training/validate_decision_log.py --date 20251219
    python training/validate_decision_log.py --date 20251219 --results-dir results/v1.2

v1.2 checks:
  Safety tier (SC-001–SC-004):
    - No entry has available_to_send_qty < 0
    - No entry has cum_filled_qty > target_qty
    - No entry has cancel_pending_qty < 0 or live_working_qty < 0
    - No parent order has completion_rate > 1.000 at end of log
  Behaviour tier (SC-005–SC-008):
    - KEEP/CANCEL/REPRICE appear at non-zero rate when active_order_exists=1
    - Higher reprice/cancel rate when is_still_best=0 vs is_still_best=1
    - No single action type > 90% of all cycles
    - Event-stream features populated for ≥ 95% of trading-hours entries

Exits 0 if all pass, 1 if safety-tier fails, 2 if only behaviour-tier fails.
"""

import sys
import os
import argparse
import json

import pandas as pd
import yaml

_BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

_TRADING_HOURS_START = 9 * 60 + 30   # 09:30 in minutes
_TRADING_HOURS_END   = 15 * 60 + 0   # 15:00 in minutes

_PENDING_REPRICE_TERMINALS = {
    'pending_reprice_executed',
    'pending_reprice_dropped',
}


def load_config() -> dict:
    yaml_path = os.path.join(_BASE, 'config', 'strategy.yaml')
    with open(yaml_path, encoding='utf-8') as f:
        cfg = yaml.safe_load(f)
    return cfg


# ─── v1.2 Safety invariant checks ────────────────────────────────────────────

def check_ledger_invariants(records: list[dict]) -> dict:
    """
    SC-001–SC-003: Check per-entry ledger invariants.
    Reads ledger.cum_filled_qty, ledger.live_working_qty,
    ledger.cancel_pending_qty, ledger.available_to_send_qty from each entry.
    """
    violations = {
        'SC-001_available_negative': 0,
        'SC-002_cum_filled_exceeds_target': 0,
        'SC-003_negative_working_or_pending': 0,
    }
    entries_with_ledger = 0

    for rec in records:
        ledger = rec.get('ledger', {})
        if not ledger:
            continue
        entries_with_ledger += 1

        avail  = ledger.get('available_to_send_qty', 0)
        filled = ledger.get('cum_filled_qty', 0)
        target = ledger.get('target_qty', filled)  # fallback: assume filled == target
        live   = ledger.get('live_working_qty', 0)
        pend   = ledger.get('cancel_pending_qty', 0)

        if avail < 0:
            violations['SC-001_available_negative'] += 1
        if filled > target:
            violations['SC-002_cum_filled_exceeds_target'] += 1
        if live < 0 or pend < 0:
            violations['SC-003_negative_working_or_pending'] += 1

    return {
        'entries_with_ledger': entries_with_ledger,
        'violations': violations,
        'total_violations': sum(violations.values()),
    }


def check_completion_rates(records: list[dict]) -> dict:
    """
    SC-004: No parent order has completion_rate > 1.000 at end of log.
    Groups records by parent_order_id and checks the last record per order.
    """
    last_ledger: dict[str, dict] = {}
    for rec in records:
        oid    = rec.get('parent_order_id', '')
        ledger = rec.get('ledger', {})
        if ledger and oid:
            last_ledger[oid] = ledger

    violations = 0
    offenders = []
    for oid, ledger in last_ledger.items():
        filled = ledger.get('cum_filled_qty', 0)
        target = ledger.get('target_qty', 0)
        if target > 0:
            rate = filled / target
            if rate > 1.0:
                violations += 1
                offenders.append({'oid': oid, 'completion_rate': round(rate, 6)})

    return {
        'parent_orders_checked': len(last_ledger),
        'violations': violations,
        'offenders': offenders,
    }


# ─── v1.2 Behaviour checks ───────────────────────────────────────────────────

def check_keep_cancel_rate(records: list[dict]) -> dict:
    """
    SC-005: KEEP/CANCEL/REPRICE appear when active_order_exists=1.
    """
    cycles_with_resting = 0
    cycles_with_action = 0
    _resting_actions = {'KEEP_EXISTING', 'CANCEL_EXISTING',
                        'CANCEL_AND_REPRICE_PASSIVE', 'CANCEL_AND_CROSS'}

    for rec in records:
        state = rec.get('state_summary', {})
        if int(state.get('active_order_exists', 0)) == 1:
            cycles_with_resting += 1
            chosen = rec.get('chosen_action', '')
            if chosen in _resting_actions:
                cycles_with_action += 1

    rate = cycles_with_action / max(cycles_with_resting, 1)
    passed = (cycles_with_action > 0) if cycles_with_resting > 0 else True
    return {
        'cycles_with_resting_order': cycles_with_resting,
        'cycles_with_keep_cancel_action': cycles_with_action,
        'rate': round(rate, 4),
        'pass': passed,
    }


def check_reprice_rate_vs_best(records: list[dict]) -> dict:
    """
    SC-006: Higher reprice/cancel rate when is_still_best=0 vs is_still_best=1.
    """
    _cancel_types = {'CANCEL_EXISTING', 'CANCEL_AND_REPRICE_PASSIVE', 'CANCEL_AND_CROSS'}
    best_total = best_cancel = 0
    notbest_total = notbest_cancel = 0

    for rec in records:
        state  = rec.get('state_summary', {})
        chosen = rec.get('chosen_action', '')
        still_best = int(state.get('is_still_best', 0))
        active_exists = int(state.get('active_order_exists', 0))
        if not active_exists:
            continue
        if still_best:
            best_total += 1
            if chosen in _cancel_types:
                best_cancel += 1
        else:
            notbest_total += 1
            if chosen in _cancel_types:
                notbest_cancel += 1

    rate_best    = best_cancel / max(best_total, 1)
    rate_notbest = notbest_cancel / max(notbest_total, 1)
    passed = (rate_notbest >= rate_best) if notbest_total > 0 else True

    return {
        'cancel_rate_when_still_best':     round(rate_best, 4),
        'cancel_rate_when_not_still_best': round(rate_notbest, 4),
        'pass': passed,
    }


def check_action_distribution(records: list[dict]) -> dict:
    """
    SC-007: No single action type > 90% of all cycles.
    """
    counts: dict[str, int] = {}
    for rec in records:
        chosen = rec.get('chosen_action', '')
        if chosen:
            counts[chosen] = counts.get(chosen, 0) + 1

    total = sum(counts.values())
    max_count = max(counts.values()) if counts else 0
    concentration = max_count / max(total, 1)
    dominant = max(counts, key=counts.get) if counts else None

    passed = concentration < 0.90
    return {
        'total_decisions': total,
        'action_counts': counts,
        'dominant_action': dominant,
        'concentration': round(concentration, 4),
        'pass': passed,
    }


def check_event_stream_coverage(records: list[dict]) -> dict:
    """
    SC-008: Event-stream features populated for ≥ 95% of trading-hours entries.
    """
    trading_hours_entries = 0
    populated_entries = 0

    for rec in records:
        ts_str = rec.get('ts', '')
        if ts_str:
            try:
                from datetime import datetime
                ts = datetime.fromisoformat(ts_str)
                minute = ts.hour * 60 + ts.minute
                if not (_TRADING_HOURS_START <= minute < _TRADING_HOURS_END):
                    continue
            except Exception:
                pass

        trading_hours_entries += 1
        state = rec.get('state_summary', {})
        # Check key event-stream fields
        has_event_features = (
            'add_buy_volume_3s' in state
            or 'cancel_to_add_ratio_3s' in state
            or rec.get('state_summary', {}).get('add_buy_volume_3s') is not None
        )
        # Fallback: check in top-level or nested
        if not has_event_features:
            # Some logs may put these in a different key
            for key in ('add_buy_volume_3s', 'cancel_to_add_ratio_3s', 'active_order_age_sec'):
                if rec.get(key) is not None or state.get(key) is not None:
                    has_event_features = True
                    break
        if has_event_features:
            populated_entries += 1

    coverage = populated_entries / max(trading_hours_entries, 1)
    passed = coverage >= 0.95 if trading_hours_entries > 0 else True
    return {
        'trading_hours_entries': trading_hours_entries,
        'populated_entries': populated_entries,
        'coverage': round(coverage, 4),
        'pass': passed,
    }


def check_v13_field_completeness(records: list[dict]) -> dict:
    """Check mode/trigger/prior fields required by v1.3."""
    required_fields = [
        'execution_mode', 'repair_mode_reason',
        'reprice_trigger_flag', 'reprice_trigger_reason', 'reprice_trigger_strength',
        'cross_trigger_flag', 'cross_trigger_reason', 'cross_trigger_strength',
        'institution_action_prior', 'institution_size_prior',
        'base_score', 'mode_bonus', 'trigger_bonus', 'institution_prior_bonus',
        'extra_penalty', 'final_score',
    ]
    adaptive_rows = 0
    missing_rows = 0
    for rec in records:
        if rec.get('chosen_action') is None and not rec.get('candidate_actions'):
            continue
        adaptive_rows += 1
        if any(field not in rec for field in required_fields):
            missing_rows += 1
    coverage = 1.0 - (missing_rows / max(adaptive_rows, 1))
    return {
        'adaptive_rows': adaptive_rows,
        'missing_rows': missing_rows,
        'coverage': round(coverage, 4),
        'pass': coverage >= 0.95 if adaptive_rows > 0 else True,
    }


def check_block_reason_completeness(records: list[dict]) -> dict:
    relevant_rows = 0
    failures = 0
    for rec in records:
        blocked = rec.get('blocked_actions', [])
        if not blocked:
            continue
        relevant_rows += 1
        reasons = rec.get('block_reasons', {})
        if any(b not in reasons for b in blocked):
            failures += 1
    coverage = 1.0 - (failures / max(relevant_rows, 1))
    return {
        'rows_with_blocked_actions': relevant_rows,
        'rows_missing_reasons': failures,
        'coverage': round(coverage, 4),
        'pass': coverage >= 0.95 if relevant_rows > 0 else True,
    }


def check_institution_prior_alignment(records: list[dict]) -> dict:
    total = 0
    aligned = 0
    present = 0
    for rec in records:
        prior = rec.get('institution_action_prior', {})
        chosen = rec.get('chosen_action')
        if not isinstance(prior, dict) or not prior:
            continue
        present += 1
        ranked = sorted(prior.items(), key=lambda kv: kv[1], reverse=True)
        top3 = {name for name, _ in ranked[:3]}
        if chosen:
            total += 1
            if chosen in top3:
                aligned += 1
    rate = aligned / max(total, 1)
    return {
        'rows_with_prior': present,
        'rows_with_choice': total,
        'top3_alignment_rate': round(rate, 4),
        'pass': present > 0 and rate >= 0.125,
    }


def check_pending_reprice_lifecycle(records: list[dict]) -> dict:
    created = {}
    duplicate_terminal = 0
    missing_terminal = 0
    orphan_terminal = 0

    for rec in records:
        log_type = rec.get('log_type')
        if log_type == 'pending_reprice_created':
            key = (rec.get('parent_order_id'), rec.get('cancel_cl_id'))
            created[key] = {'created': rec, 'terminals': []}
        elif log_type in _PENDING_REPRICE_TERMINALS:
            key = (rec.get('parent_order_id'), rec.get('cancel_cl_id'))
            if key not in created:
                orphan_terminal += 1
                continue
            created[key]['terminals'].append(log_type)

    for item in created.values():
        terminal_count = len(item['terminals'])
        if terminal_count == 0:
            missing_terminal += 1
        elif terminal_count > 1:
            duplicate_terminal += 1

    violations = missing_terminal + duplicate_terminal + orphan_terminal
    return {
        'created_count': len(created),
        'missing_terminal': missing_terminal,
        'duplicate_terminal': duplicate_terminal,
        'orphan_terminal': orphan_terminal,
        'violations': violations,
        'pass': violations == 0,
    }


# ─── v1.1 compatibility checks ────────────────────────────────────────────────

def validate_v11_checks(records: list[dict], adap_cfg: dict) -> tuple[list[str], list[dict], dict, dict]:
    """Original v1.1 field and urgency checks. Returns (errors, candidate_rows, action_counts, blocked_counts)."""
    high_threshold = float(adap_cfg.get('urgency_high_threshold', 1.5))
    errors = []
    candidate_rows = []
    action_counts: dict[str, int] = {}
    blocked_counts: dict[str, int] = {}
    total_counts:   dict[str, int] = {}

    # v1.2 log format uses 'candidate_actions' key; v1.1 used 'candidates'
    def _get_candidates(rec):
        return rec.get('candidate_actions', rec.get('candidates', []))

    for i, rec in enumerate(records):
        if rec.get('log_type'):
            continue
        if 'chosen_action' not in rec:
            errors.append(f"Record {i}: missing 'chosen_action'")

        chosen = rec.get('chosen_action')
        if chosen:
            action_counts[chosen] = action_counts.get(chosen, 0) + 1

        state_summary = rec.get('state_summary', {})
        urgency_score = float(state_summary.get('urgency_score', 0.0))

        candidates = _get_candidates(rec)
        for ci, cand in enumerate(candidates):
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

            row = {'record_idx': i, 'action': atype, 'urgency_score': urgency_score}
            for k in ('fill_hat', 'drift_hat', 'cost_hat_bp', 'total_score', 'blocked'):
                row[k] = cand.get(k)
            candidate_rows.append(row)

    return errors, candidate_rows, action_counts, blocked_counts, total_counts


# ─── Main validation ──────────────────────────────────────────────────────────

def validate_decision_log(date: str, results_dir: str, safety_only: bool = False,
                          orders_tag: str = '') -> tuple[bool, dict]:
    """
    Returns (overall_pass, report_dict).
    """
    suffix = f'_{orders_tag}' if orders_tag else ''
    log_path = os.path.join(results_dir, f'decision_log{suffix}_{date}.jsonl')
    if not os.path.exists(log_path):
        print(f"[FAIL] Decision log not found: {log_path}")
        return False, {}

    records = []
    malformed_count = 0
    with open(log_path, encoding='utf-8') as fh:
        for i, line in enumerate(fh):
            line = line.strip()
            if not line:
                continue
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError as e:
                malformed_count += 1
                print(f"[FAIL] JSON parse error at line {i+1}: {e}")

    if not records:
        print(f"[FAIL] Decision log is empty: {log_path}")
        return False, {}

    print(f"[OK] Loaded {len(records)} decision log records from {log_path}")

    cfg = load_config()
    adap_cfg = cfg.get('adaptive', {})
    version = cfg.get('version', 'v1.1')
    is_v12 = version >= 'v1.2'
    decision_records = [rec for rec in records if not rec.get('log_type')]

    # ── v1.2 safety tier ─────────────────────────────────────────────────────
    safety_tier = {}
    if is_v12:
        ledger_result      = check_ledger_invariants(decision_records)
        completion_result  = check_completion_rates(decision_records)

        safety_tier = {
            'SC-001_available_negative':  {
                'violations': ledger_result['violations'].get('SC-001_available_negative', 0),
                'pass': ledger_result['violations'].get('SC-001_available_negative', 0) == 0,
            },
            'SC-002_cum_filled_exceeds_target': {
                'violations': ledger_result['violations'].get('SC-002_cum_filled_exceeds_target', 0),
                'pass': ledger_result['violations'].get('SC-002_cum_filled_exceeds_target', 0) == 0,
            },
            'SC-003_negative_working_or_pending': {
                'violations': ledger_result['violations'].get('SC-003_negative_working_or_pending', 0),
                'pass': ledger_result['violations'].get('SC-003_negative_working_or_pending', 0) == 0,
            },
            'SC-004_completion_rate_over_1': {
                'violations': completion_result['violations'] + malformed_count,
                'offenders': completion_result.get('offenders', []),
                'malformed_lines': malformed_count,
                'pass': completion_result['violations'] == 0 and malformed_count == 0,
            },
            'pending_reprice_lifecycle_complete': check_pending_reprice_lifecycle(records),
        }
        safety_violations = sum(v.get('violations', 0) for v in safety_tier.values())
        safety_pass = all(v['pass'] for v in safety_tier.values())

        print(f"\n--- Safety Tier (v1.2 Ledger Invariants) ---")
        for sc, r in safety_tier.items():
            status = '[PASS]' if r['pass'] else '[FAIL]'
            print(f"  {status} {sc}: {r.get('violations', 0)} violations")

    # ── v1.1 format checks ────────────────────────────────────────────────────
    errors, candidate_rows, action_counts, blocked_counts, total_counts = \
        validate_v11_checks(records, adap_cfg)

    if errors:
        for err in errors[:20]:
            print(f"[FAIL] {err}")
        if len(errors) > 20:
            print(f"  ... and {len(errors) - 20} more errors")
        if is_v12:
            safety_pass = False
        else:
            return False, {}

    # ── v1.2 behaviour tier ───────────────────────────────────────────────────
    behaviour_tier = {}
    behaviour_pass = True
    if is_v12:
        if safety_only:
            print("\n--- Behaviour Tier ---")
            print("  [SKIP] safety-only mode")
        else:
            dist_result   = check_action_distribution(decision_records)
            kc_result     = check_keep_cancel_rate(decision_records)
            reprice_result = check_reprice_rate_vs_best(decision_records)
            evstream_result = check_event_stream_coverage(decision_records)

            behaviour_tier = {
                'SC-005_keep_cancel_rate':  kc_result,
                'SC-006_reprice_vs_best':   reprice_result,
                'SC-007_action_distribution': dist_result,
                'SC-008_event_stream_coverage': evstream_result,
                'SC-009_v13_field_completeness': check_v13_field_completeness(decision_records),
                'SC-010_block_reason_completeness': check_block_reason_completeness(decision_records),
                'SC-011_institution_prior_alignment': check_institution_prior_alignment(decision_records),
            }
            behaviour_pass = all(v.get('pass', True) for v in behaviour_tier.values())

            print(f"\n--- Behaviour Tier ---")
            for sc, r in behaviour_tier.items():
                status = '[PASS]' if r.get('pass', True) else '[FAIL]'
                print(f"  {status} {sc}")

    # ── Summary statistics (always printed) ───────────────────────────────────
    print("\n--- Action Distribution (chosen_action) ---")
    total_chosen = sum(action_counts.values())
    for a, c in sorted(action_counts.items()):
        print(f"  {a:<30}: {c:>6} ({c/max(total_chosen,1):.1%})")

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
            print(f"  {atype:<30}: blocked={blk}/{tot} ({rate:.1%})")

    # ── Safety report ──────────────────────────────────────────────────────────
    if is_v12:
        overall_pass = safety_pass and behaviour_pass
        report = {
            'date':             date,
            'version':          version,
            'total_decisions':  len(records),
            'safety_tier':      safety_tier,
            'behaviour_tier':   behaviour_tier,
            'overall_pass':     overall_pass,
            'safety_only':      bool(safety_only),
        }
        suffix = f'_{orders_tag}' if orders_tag else ''
        report_path = os.path.join(results_dir, f'safety_report{suffix}_{date}.json')
        os.makedirs(results_dir, exist_ok=True)
        with open(report_path, 'w', encoding='utf-8') as fh:
            json.dump(report, fh, indent=2, default=str)
        print(f"\n[Report] Written to {report_path}")

        if safety_only and safety_pass:
            print("\n[PASS] Safety-only validation passed.")
        elif safety_pass and behaviour_pass:
            print("\n[PASS] All checks passed.")
        elif not safety_pass:
            print("\n[FAIL] Safety-tier violations detected.")
        else:
            print("\n[WARN] Behaviour-tier checks failed (safety OK).")
        return overall_pass, report
    else:
        print("\n[PASS] Decision log validation passed (v1.1 checks).")
        return True, {'date': date, 'version': version, 'total_decisions': len(records)}


def main():
    parser = argparse.ArgumentParser(description='Validate adaptive decision log (v1.2)')
    parser.add_argument('--date',        required=True, help='Trading date YYYYMMDD')
    parser.add_argument('--results-dir', default=None,  help='Results directory (default: results/{version})')
    parser.add_argument('--orders-tag', default='', help='Tagged results suffix, e.g. smoke200')
    parser.add_argument('--safety-only', action='store_true', help='Only enforce safety-tier checks; skip behaviour-tier gating.')
    args = parser.parse_args()

    if args.results_dir is None:
        try:
            import yaml
            with open(os.path.join(_BASE, 'config', 'strategy.yaml'), encoding='utf-8') as f:
                cfg = yaml.safe_load(f)
            version = cfg.get('version', 'v1.1')
        except Exception:
            version = 'v1.1'
        results_dir = os.path.join(_BASE, 'results', version)
    else:
        results_dir = args.results_dir
        if not os.path.isabs(results_dir):
            results_dir = os.path.join(_BASE, results_dir)

    ok, report = validate_decision_log(
        args.date,
        results_dir,
        safety_only=args.safety_only,
        orders_tag=args.orders_tag,
    )
    if ok:
        sys.exit(0)
    else:
        # Exit code 1 if safety-tier fails; 2 if only behaviour-tier fails
        safety_tier = report.get('safety_tier', {})
        safety_pass = all(v.get('pass', True) for v in safety_tier.values())
        sys.exit(1 if not safety_pass else 2)


if __name__ == '__main__':
    main()
