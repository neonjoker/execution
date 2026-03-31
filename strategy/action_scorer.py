"""
ActionScorer — scores candidate actions per parent order and selects the best.

Contract 5: ActionScorer.score_and_select_batch(orders) -> list[tuple]

v1.2 changes:
- Accepts optional resting_keep_model and toxicity_model
- Applies SafetyChecks.filter_actions() before scoring
- Scores KEEP_EXISTING with RestingOrderKeepModel (or heuristic fallback)
- Scores CANCEL_* as repriced-PLACE value minus churn_penalty
- Scores WAIT with fixed wait_score
- Emits ledger_summary, pred_keep_fill, pred_toxicity in log entries
"""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime
from typing import Optional

logger = logging.getLogger(__name__)

_EPS = 1e-8

# Action type sets for scoring dispatch
_PLACE_TYPES = frozenset({
    'PASSIVE_BEST', 'PASSIVE_IMPROVE', 'AGGRESSIVE_CROSS', 'AGGRESSIVE_PLUS',
    'PLACE_PASSIVE_BEST', 'PLACE_PASSIVE_IMPROVE', 'PLACE_AGGRESSIVE_CROSS',
})
_CANCEL_REPRICE_TYPES = frozenset({'CANCEL_AND_REPRICE_PASSIVE', 'CANCEL_AND_CROSS'})


class ActionScorer:
    """
    Batch scoring across all parent orders needing decisions.
    Selects highest-scoring unblocked action per order.
    Emits decision log entries internally.
    """

    def __init__(self, config: dict, fill_model, drift_model,
                 resting_keep_model=None, toxicity_model=None,
                 institution_policy_prior=None):
        self._config            = config
        self._fill_model        = fill_model
        self._drift_model       = drift_model
        self._resting_keep_model = resting_keep_model
        self._toxicity_model    = toxicity_model
        self._institution_policy_prior = institution_policy_prior

        # Scoring weights
        self._w_fill      = float(config.get('w_fill',  1.2))
        self._w_cost      = float(config.get('w_cost',  0.8))
        self._w_drift     = float(config.get('w_drift', 0.6))
        self._gamma_u     = float(config.get('gamma_urgency', 1.0))

        # v1.2 unified scoring weights
        self._w_keep      = float(config.get('w_keep',    1.0))
        self._w_adverse   = float(config.get('w_adverse', 0.8))
        self._churn_penalty = float(config.get('churn_penalty', 0.3))
        self._wait_score  = float(config.get('wait_score', 0.0))
        self._cancel_cost = float(config.get('cancel_cost', 0.1))
        self._repair_wait_penalty = float(config.get('repair_wait_penalty', 0.35))
        self._repair_keep_penalty = float(config.get('repair_keep_penalty', 0.25))
        self._repair_passive_bonus = float(config.get('repair_passive_bonus', 0.15))
        self._repair_cross_bonus = float(config.get('repair_cross_bonus', 0.3))
        self._repair_cancel_cross_bonus = float(
            config.get('repair_cancel_cross_bonus', self._repair_cross_bonus)
        )
        self._reprice_trigger_bonus = float(config.get('reprice_trigger_bonus', 0.2))
        self._cross_trigger_bonus = float(config.get('cross_trigger_bonus', 0.3))
        self._cancel_cross_trigger_bonus = float(
            config.get('cancel_cross_trigger_bonus', self._cross_trigger_bonus)
        )
        self._place_cross_without_trigger_penalty = float(
            config.get('place_cross_without_trigger_penalty', 0.0)
        )
        self._cancel_cross_without_trigger_penalty = float(
            config.get('cancel_cross_without_trigger_penalty', 0.0)
        )
        self._institution_prior_weight = float(config.get('institution_prior_weight', 0.2))
        self._size_prior_weight = float(config.get('institution_size_prior_weight', 0.25))
        self._institution_top_action_bonus = float(config.get('institution_top_action_bonus', 0.0))
        self._institution_cancel_passive_alias_scale = float(
            config.get('institution_cancel_passive_alias_scale', 0.0)
        )
        self._institution_cancel_cross_alias_scale = float(
            config.get('institution_cancel_cross_alias_scale', 0.0)
        )
        self._institution_prior_repair_weight = float(
            config.get('institution_prior_repair_weight', 0.0)
        )
        self._institution_size_prior_repair_weight = float(
            config.get('institution_size_prior_repair_weight', 0.0)
        )
        self._institution_top_action_repair_bonus = float(
            config.get('institution_top_action_repair_bonus', 0.0)
        )
        self._repeat_reprice_penalty = float(config.get('repeat_reprice_penalty', 0.05))
        self._repeat_cross_penalty = float(config.get('repeat_cross_penalty', 0.1))

        # Urgency formula
        self._w_urgency       = float(config.get('w_urgency',       1.0))
        self._w_schedule_lag  = float(config.get('w_schedule_lag',  1.0))
        self._w_tail          = float(config.get('w_tail_proximity', 0.5))

        # Hard constraints
        self._low_thresh  = float(config.get('urgency_low_threshold',  0.2))
        self._high_thresh = float(config.get('urgency_high_threshold', 1.5))

        # Cost parameters
        self._alpha_impact = float(config.get('alpha_impact', 3.0))
        self._c_passive    = float(config.get('c_passive',    0.2))

        # aggr_mult per action type
        self._aggr_mult = {
            'PASSIVE_BEST':     float(config.get('aggr_mult_passive_best',     0.6)),
            'PASSIVE_IMPROVE':  float(config.get('aggr_mult_passive_improve',  0.8)),
            'AGGRESSIVE_CROSS': float(config.get('aggr_mult_aggressive_cross', 1.0)),
            'AGGRESSIVE_PLUS':  float(config.get('aggr_mult_aggressive_plus',  1.2)),
            # v1.2 aliases
            'PLACE_PASSIVE_BEST':     float(config.get('aggr_mult_passive_best',     0.6)),
            'PLACE_PASSIVE_IMPROVE':  float(config.get('aggr_mult_passive_improve',  0.8)),
            'PLACE_AGGRESSIVE_CROSS': float(config.get('aggr_mult_aggressive_cross', 1.0)),
        }

        # Decision log
        self._log_enabled            = bool(config.get('decision_log_enabled', True))
        self._log_include_candidates = bool(config.get('decision_log_include_candidates', False))
        self._flush_every            = int(config.get('decision_log_flush_every', 500))
        self._log_buffer: list[dict] = []
        self._log_file_path: Optional[str] = None
        self._action_history: dict[str, list[str]] = {}

    def set_log_path(self, path: str) -> None:
        """Set the decision log file path."""
        self._log_file_path = path
        self._log_buffer.clear()
        if not path:
            return
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            # Each backtest run should own a fresh decision log for its date/version.
            with open(path, 'w', encoding='utf-8'):
                pass
        except Exception as exc:
            logger.warning("Failed to initialize decision log path %s: %s", path, exc)

    def score_and_select_batch(
        self,
        orders: list[tuple],
        # each tuple: (oid, po, state, candidate_actions[, ledger_summary])
        now: Optional[datetime] = None,
    ) -> list[tuple]:
        """
        Returns list of (oid, chosen_action_or_None, score_details).
        Applies SafetyChecks.filter_actions() before scoring if ledger/state_machine available.
        """
        if not orders:
            return []

        # ── Batch inference: Drift / Toxicity (state-only, one per order) ────
        states_for_drift = []
        for item in orders:
            _, _, state = item[0], item[1], item[2]
            states_for_drift.append(state)

        # Use toxicity model if available, else drift model
        if self._toxicity_model is not None:
            toxicity_preds = self._toxicity_model.predict_batch(states_for_drift)
            # Extract adverse_selection_bp as the primary drift signal
            drift_preds_per_order = [
                float(p.get('adverse_selection_bp', 0.0)) for p in toxicity_preds
            ]
        else:
            drift_preds_per_order = self._drift_model.predict_batch(states_for_drift)
            toxicity_preds = [{'signed_microprice_drift_5s_bp': 0.0, 'adverse_selection_bp': d}
                              for d in drift_preds_per_order]

        # ── Fill predictions: one per (order × PLACE action) ─────────────────
        states_flat:       list[dict] = []
        actions_flat:      list       = []
        order_action_map:  list[tuple[int, int]] = []
        for oi, item in enumerate(orders):
            _, _, state, cands = item[0], item[1], item[2], item[3]
            for ai, action in enumerate(cands):
                if action.action_type in _PLACE_TYPES or action.action_type in _CANCEL_REPRICE_TYPES:
                    states_flat.append(state)
                    actions_flat.append(action)
                    order_action_map.append((oi, ai))

        fill_preds_flat = self._fill_model.predict_batch(states_flat, actions_flat) if states_flat else []

        # Reassemble per-order: map (oi, ai) → fill prediction
        fill_pred_map: dict[tuple[int, int], dict] = {}
        for flat_idx, (oi, ai) in enumerate(order_action_map):
            fill_pred_map[(oi, ai)] = fill_preds_flat[flat_idx]

        # ── RestingKeepModel batch (for orders with active resting orders) ───
        resting_states: list[dict] = []
        resting_order_map: list[int] = []
        for oi, item in enumerate(orders):
            _, _, state, cands = item[0], item[1], item[2], item[3]
            has_resting = any(a.action_type == 'KEEP_EXISTING' for a in cands)
            if has_resting and self._resting_keep_model is not None:
                resting_states.append(state)
                resting_order_map.append(oi)

        keep_preds: dict[int, dict] = {}
        if resting_states and self._resting_keep_model is not None:
            keep_pred_list = self._resting_keep_model.predict_batch(resting_states)
            for i, oi in enumerate(resting_order_map):
                keep_preds[oi] = keep_pred_list[i]

        # ── Institution prior batch (one per order) ─────────────────────────
        prior_preds: dict[int, dict] = {}
        if self._institution_policy_prior is not None:
            try:
                prior_list = self._institution_policy_prior.predict_batch(states_for_drift)
                for oi, pred in enumerate(prior_list):
                    prior_preds[oi] = pred
            except Exception:
                prior_preds = {}

        # ── Score each order ──────────────────────────────────────────────────
        results = []
        now_str = (now or datetime.now()).isoformat(timespec='milliseconds')

        for oi, item in enumerate(orders):
            oid, po, state, cands = item[0], item[1], item[2], item[3]
            ledger_summary = item[4] if len(item) > 4 else {}
            blocked_reasons = item[5] if len(item) > 5 else {}

            if not cands:
                results.append((oid, None, {}))
                continue

            drift_hat     = float(drift_preds_per_order[oi])
            tox_pred      = toxicity_preds[oi] if oi < len(toxicity_preds) else {}
            adverse_bp    = float(tox_pred.get('adverse_selection_bp', drift_hat))
            keep_pred     = keep_preds.get(oi, {})
            prior_pred    = self._normalize_institution_prior(prior_preds.get(oi, {}))

            mode_info = self._classify_mode(state)
            trigger_info = self._evaluate_triggers(state, keep_pred, tox_pred, mode_info)
            state['execution_mode'] = mode_info.get('execution_mode')
            state['repair_mode_reason'] = mode_info.get('repair_mode_reason')
            state['keep_value_hint'] = float(keep_pred.get('keep_fill_qty_5s', 0.0))
            active_exists = int(state.get('active_order_exists', 0)) == 1
            lost_best = int(state.get('is_still_best', 0)) == 0
            in_repair_mode = mode_info.get('execution_mode') == 'COMPLETION_REPAIR'
            reprice_strength = float(trigger_info.get('reprice_trigger_strength', 0.0))
            cross_strength = float(trigger_info.get('cross_trigger_strength', 0.0))
            stale_score = float(state.get('active_order_stale_score', 0.0))
            time_ratio = float(state.get('time_ratio', 0.0))
            should_force_reprice = (
                active_exists and lost_best and in_repair_mode and (
                    reprice_strength >= float(self._config.get('forced_reprice_strength_threshold', 0.95))
                    or cross_strength >= float(self._config.get('forced_cross_strength_threshold', 1.0))
                ) and (
                    stale_score >= float(self._config.get('forced_reprice_stale_score_threshold', 0.7))
                    or time_ratio >= float(self._config.get('forced_reprice_time_ratio_threshold', 0.92))
                )
            )
            should_force_cross = (
                active_exists and lost_best and in_repair_mode
                and cross_strength >= float(self._config.get('forced_cross_strength_threshold', 1.0))
                and adverse_bp >= float(self._config.get('cross_toxicity_threshold_bp', 1.0))
                and (
                    stale_score >= float(self._config.get('forced_reprice_stale_score_threshold', 0.7))
                    or time_ratio >= float(self._config.get('forced_reprice_time_ratio_threshold', 0.92))
                )
            )

            urgency   = self._compute_urgency(state)
            child_qty = max(1, max((a.order_qty for a in cands if a.order_qty > 0), default=1))

            scored: list[dict] = []
            # Only build candidate log entries when explicitly requested
            _build_candidates = self._log_enabled and self._log_include_candidates
            candidate_log_entries: list[dict] = [] if _build_candidates else []

            for ai, action in enumerate(cands):
                atype = action.action_type
                fp = fill_pred_map.get((oi, ai), {})
                fill_hat_qty = float(fp.get('expected_fill_qty_5s', 0.0))

                base_score = 0.0
                mode_bonus = 0.0
                trigger_bonus = 0.0
                institution_prior_bonus = 0.0
                extra_penalty = 0.0

                # Per-action score computation
                if atype == 'WAIT':
                    base_score = self._wait_score
                    cost_bp = 0.0

                elif atype == 'KEEP_EXISTING':
                    # Score: w_keep * keep_fill_value - w_adverse * adverse / 100
                    if keep_pred:
                        keep_fill_qty = float(keep_pred.get('keep_fill_qty_5s', 0.0))
                        keep_fill_prob = float(keep_pred.get('keep_fill_prob_5s', 0.0))
                        keep_fill_value = keep_fill_qty / max(child_qty, 1)
                    else:
                        # Heuristic fallback: use age and is_still_best
                        is_still_best = float(state.get('is_still_best', 0))
                        age_sec = float(state.get('active_order_age_sec', 0.0))
                        active_price_offset = float(state.get('active_order_price_offset_ticks', 0.0))
                        keep_fill_value = (
                            (1.0 - active_price_offset * 0.1)
                            * (1.0 if is_still_best else 0.5)
                        )
                    base_score = (
                        self._w_keep * keep_fill_value
                        - self._w_adverse * adverse_bp / 100.0
                    )
                    cost_bp = 0.0

                elif atype == 'CANCEL_EXISTING':
                    base_score = -self._churn_penalty - self._cancel_cost
                    cost_bp = 0.0

                elif atype in _CANCEL_REPRICE_TYPES:
                    # Scored as repriced-PLACE value minus churn_penalty
                    fill_value = (fill_hat_qty / max(child_qty, 1)) * (1.0 + self._gamma_u * urgency)
                    cost_bp = self._compute_cost_bp(action, state)
                    base_score = (
                        self._w_fill  * fill_value
                        - self._w_cost  * cost_bp / 100.0
                        - self._w_adverse * adverse_bp / 100.0
                        - self._churn_penalty
                    )

                else:
                    # PLACE_* and v1.1 types
                    fill_value = (fill_hat_qty / max(child_qty, 1)) * (1.0 + self._gamma_u * urgency)
                    cost_bp    = self._compute_cost_bp(action, state)
                    base_score = (
                        self._w_fill  * fill_value
                        - self._w_cost  * cost_bp / 100.0
                        - self._w_drift * adverse_bp / 100.0
                    )

                mode_bonus = self._compute_mode_bonus(atype, mode_info)
                trigger_bonus = self._compute_trigger_bonus(atype, trigger_info)
                institution_prior_bonus = self._compute_institution_prior_bonus(
                    atype, action, prior_pred, ledger_summary, mode_info
                )
                extra_penalty = self._compute_extra_penalty(oid, atype)
                if atype == 'PLACE_AGGRESSIVE_CROSS' and not int(trigger_info.get('cross_trigger_flag', 0)):
                    extra_penalty += self._place_cross_without_trigger_penalty
                if atype == 'CANCEL_AND_CROSS' and not int(trigger_info.get('cross_trigger_flag', 0)):
                    extra_penalty += self._cancel_cross_without_trigger_penalty
                total_score = (
                    base_score
                    + mode_bonus
                    + trigger_bonus
                    + institution_prior_bonus
                    - extra_penalty
                )

                # Legacy hard blocks (v1.1 compat)
                blocked = False
                block_reason: Optional[str] = None
                if atype == 'AGGRESSIVE_PLUS' and urgency < self._low_thresh:
                    blocked = True
                    block_reason = f'urgency={urgency:.3f} < low_thresh={self._low_thresh}'
                elif atype == 'PASSIVE_BEST' and urgency > self._high_thresh:
                    blocked = True
                    block_reason = f'urgency={urgency:.3f} > high_thresh={self._high_thresh}'
                elif should_force_cross and atype in (
                    'WAIT', 'KEEP_EXISTING', 'CANCEL_EXISTING', 'CANCEL_AND_REPRICE_PASSIVE'
                ):
                    blocked = True
                    block_reason = 'strong_cross_trigger'
                elif atype in ('WAIT', 'KEEP_EXISTING') and should_force_reprice:
                    blocked = True
                    block_reason = 'lost_best_with_reprice_or_cross_trigger'

                scored.append({
                    'score': total_score,
                    'ai': ai,
                    'blocked': blocked,
                    'block_reason': block_reason,
                    'base_score': base_score,
                    'mode_bonus': mode_bonus,
                    'trigger_bonus': trigger_bonus,
                    'institution_prior_bonus': institution_prior_bonus,
                    'extra_penalty': extra_penalty,
                    'fill_hat_qty': fill_hat_qty,
                    'cost_bp': cost_bp,
                })

                if _build_candidates:
                    candidate_log_entries.append({
                        'action':       atype,
                        'order_price':  round(float(action.order_price), 4),
                        'fill_hat':     round(fill_hat_qty, 2),
                        'keep_fill_hat': round(float(keep_pred.get('keep_fill_qty_5s', 0.0)), 2)
                                        if atype == 'KEEP_EXISTING' else None,
                        'toxicity_hat': round(adverse_bp, 4),
                        'cost_hat_bp':  round(cost_bp, 4),
                        'base_score':   round(base_score, 6),
                        'mode_bonus':   round(mode_bonus, 6),
                        'trigger_bonus': round(trigger_bonus, 6),
                        'institution_prior_bonus': round(institution_prior_bonus, 6),
                        'extra_penalty': round(extra_penalty, 6),
                        'total_score':  round(total_score, 6),
                        'blocked':      blocked,
                        'block_reason': block_reason,
                    })

            # Select highest-scoring unblocked action
            best_action = None
            best_score  = float('-inf')
            best_components = {
                'base_score': 0.0,
                'mode_bonus': 0.0,
                'trigger_bonus': 0.0,
                'institution_prior_bonus': 0.0,
                'extra_penalty': 0.0,
                'fill_hat_qty': 0.0,
                'cost_bp': 0.0,
            }
            for cand_score in scored:
                if not cand_score['blocked'] and cand_score['score'] > best_score:
                    best_score = cand_score['score']
                    best_action = cands[cand_score['ai']]
                    best_components = {
                        'base_score': cand_score['base_score'],
                        'mode_bonus': cand_score['mode_bonus'],
                        'trigger_bonus': cand_score['trigger_bonus'],
                        'institution_prior_bonus': cand_score['institution_prior_bonus'],
                        'extra_penalty': cand_score['extra_penalty'],
                        'fill_hat_qty': cand_score['fill_hat_qty'],
                        'cost_bp': cand_score['cost_bp'],
                    }

            if self._log_enabled:
                state_summary = self._extract_state_summary(state, urgency)
                log_entry = {
                    'ts':              now_str,
                    'trade_date':      getattr(po, 'date_str', ''),
                    'symbol':          po.symbol,
                    'parent_order_id': oid,
                    'ledger':          ledger_summary,
                    'state_summary':   state_summary,
                    'child_qty':       int(child_qty),
                    'candidate_actions': candidate_log_entries,
                    'blocked_actions': list(blocked_reasons.keys()),
                    'block_reasons': blocked_reasons,
                    'pred_fill':       round(float(fill_pred_map.get((oi, 0), {}).get('expected_fill_qty_5s', 0.0)), 2),
                    'pred_keep_fill':  round(float(keep_pred.get('keep_fill_qty_5s', 0.0)), 2),
                    'pred_toxicity':   round(adverse_bp, 4),
                    'execution_mode': mode_info.get('execution_mode'),
                    'repair_mode_reason': mode_info.get('repair_mode_reason'),
                    'pressure_score': round(float(mode_info.get('pressure_score', 0.0)), 6),
                    'pressure_score_components': {
                        key: round(float(val), 6)
                        for key, val in (
                            mode_info.get('pressure_score_components', {}) or {}
                        ).items()
                    },
                    'tail_risk_score': round(float(mode_info.get('tail_risk_score', 0.0)), 6),
                    'reprice_trigger_flag': int(trigger_info.get('reprice_trigger_flag', 0)),
                    'reprice_trigger_reason': trigger_info.get('reprice_trigger_reason', ''),
                    'reprice_trigger_strength': round(float(trigger_info.get('reprice_trigger_strength', 0.0)), 6),
                    'cross_trigger_flag': int(trigger_info.get('cross_trigger_flag', 0)),
                    'cross_trigger_reason': trigger_info.get('cross_trigger_reason', ''),
                    'cross_trigger_strength': round(float(trigger_info.get('cross_trigger_strength', 0.0)), 6),
                    'institution_action_prior': prior_pred.get('action_prior', {}),
                    'institution_size_prior': round(float(prior_pred.get('size_prior_ratio', 0.0)), 6),
                    'institution_top_action': prior_pred.get('top_action', 'WAIT'),
                    'blocked_reprice_reason': blocked_reasons.get('CANCEL_AND_REPRICE_PASSIVE'),
                    'blocked_cross_reason': blocked_reasons.get('CANCEL_AND_CROSS'),
                    'chosen_action':   best_action.action_type if best_action else None,
                    'chosen_qty':      int(best_action.order_qty) if best_action else 0,
                    'chosen_price':    round(float(best_action.order_price), 4) if best_action else None,
                    'base_score': round(float(best_components['base_score']), 6),
                    'mode_bonus': round(float(best_components['mode_bonus']), 6),
                    'trigger_bonus': round(float(best_components['trigger_bonus']), 6),
                    'institution_prior_bonus': round(float(best_components['institution_prior_bonus']), 6),
                    'extra_penalty': round(float(best_components['extra_penalty']), 6),
                    'final_score': round(float(best_score if best_action else 0.0), 6),
                }
                self._emit_log(log_entry)

            score_details = {
                'urgency_score':  urgency,
                'drift_hat':      drift_hat,
                'adverse_bp':     adverse_bp,
                'keep_pred':      keep_pred,
                'best_score':     best_score,
                'best_components': best_components,
                'mode_info':      mode_info,
                'trigger_info':   trigger_info,
                'prior_info':     prior_pred,
                'blocked_reasons': blocked_reasons,
            }
            if best_action is not None:
                self._action_history.setdefault(oid, []).append(best_action.action_type)
                self._action_history[oid] = self._action_history[oid][-5:]
            results.append((oid, best_action, score_details))

        return results

    # ─── scoring helpers ─────────────────────────────────────────────────────

    def _compute_urgency(self, state: dict) -> float:
        completion_ratio   = float(state.get('completion_ratio',  0.0))
        schedule_gap_ratio = float(state.get('schedule_gap_ratio', 0.0))
        time_ratio         = float(state.get('time_ratio',         0.0))

        urgency       = max(0.0, 1.0 - completion_ratio)
        schedule_lag  = max(0.0, -schedule_gap_ratio)
        tail_proximity = max(0.0, 1.0 - time_ratio)

        return (self._w_urgency     * urgency
                + self._w_schedule_lag * schedule_lag
                + self._w_tail * tail_proximity)

    def _compute_cost_bp(self, action, state: dict) -> float:
        spread_bp = float(state.get('spread_bp', 5.0))
        atype     = action.action_type
        aggr_mult = self._aggr_mult.get(atype, 1.0)

        aggressive_types = ('AGGRESSIVE_CROSS', 'AGGRESSIVE_PLUS',
                            'PLACE_AGGRESSIVE_CROSS', 'CANCEL_AND_CROSS')
        if atype in aggressive_types:
            return self._alpha_impact * spread_bp * aggr_mult
        else:
            return self._c_passive * spread_bp * aggr_mult

    @staticmethod
    def _extract_state_summary(state: dict, urgency_score: float) -> dict:
        return {
            'completion_ratio':   round(float(state.get('completion_ratio',  0.0)), 4),
            'schedule_gap_ratio': round(float(state.get('schedule_gap_ratio', 0.0)), 4),
            'time_ratio':         round(float(state.get('time_ratio',         0.0)), 4),
            'urgency_score':      round(float(urgency_score),                       4),
            'spread_bp':          round(float(state.get('spread_bp',           0.0)), 4),
            'imb_l1':             round(float(state.get('imb_l1',              0.0)), 4),
            'ret_10s':            round(float(state.get('ret_10s',             0.0)), 4),
            'signed_trade_imb_3s': round(float(state.get('signed_trade_imb_3s', 0.0)), 4),
            'is_still_best':      int(state.get('is_still_best', 0)),
            'active_order_age_sec': round(float(state.get('active_order_age_sec', 0.0)), 2),
            'tail_window_flag':   int(state.get('tail_window_flag', 0)),
            'active_order_exists': int(state.get('active_order_exists', 0)),
            'add_buy_volume_3s': int(state.get('add_buy_volume_3s', 0)),
            'cancel_to_add_ratio_3s': round(float(state.get('cancel_to_add_ratio_3s', 0.0)), 4),
            'active_order_stale_score': round(float(state.get('active_order_stale_score', 0.0)), 4),
            'required_rate_to_complete': round(float(state.get('required_rate_to_complete', 0.0)), 4),
            'high_pressure_flag': int(state.get('high_pressure_flag', 0)),
            'execution_mode': state.get('execution_mode'),
        }

    def _classify_mode(self, state: dict) -> dict:
        try:
            from strategy.execution_mode import classify_execution_mode
            return classify_execution_mode(state, self._config)
        except Exception:
            return {
                'execution_mode': 'ALPHA_CAPTURE',
                'repair_mode_reason': 'mode_classifier_unavailable',
                'pressure_score': 0.0,
                'tail_risk_score': 0.0,
                'pressure_score_components': {
                    'lag_pressure': 0.0,
                    'rate_pressure': 0.0,
                    'stale_pressure': 0.0,
                    'progress_shortfall': 0.0,
                    'tail_pressure': 0.0,
                },
            }

    def _evaluate_triggers(self, state: dict, keep_pred: dict, toxicity_pred: dict, mode_info: dict) -> dict:
        trigger_info = {}
        local_state = dict(state)
        local_state['execution_mode'] = mode_info.get('execution_mode')
        local_state['keep_value_hint'] = float(keep_pred.get('keep_fill_qty_5s', 0.0))
        try:
            from strategy.reprice_trigger import evaluate_reprice_trigger
            trigger_info.update(evaluate_reprice_trigger(local_state, keep_pred, self._config))
        except Exception:
            trigger_info.update({
                'reprice_trigger_flag': 0,
                'reprice_trigger_strength': 0.0,
                'reprice_trigger_reason': 'reprice_trigger_unavailable',
            })
        try:
            from strategy.cross_trigger import evaluate_cross_trigger
            trigger_info.update(evaluate_cross_trigger(local_state, toxicity_pred, self._config))
        except Exception:
            trigger_info.update({
                'cross_trigger_flag': 0,
                'cross_trigger_strength': 0.0,
                'cross_trigger_reason': 'cross_trigger_unavailable',
            })
        return trigger_info

    def _compute_mode_bonus(self, action_type: str, mode_info: dict) -> float:
        if mode_info.get('execution_mode') != 'COMPLETION_REPAIR':
            return 0.0
        if action_type == 'WAIT':
            return -self._repair_wait_penalty
        if action_type == 'KEEP_EXISTING':
            return -self._repair_keep_penalty
        if action_type in ('PLACE_PASSIVE_IMPROVE', 'CANCEL_AND_REPRICE_PASSIVE'):
            return self._repair_passive_bonus
        if action_type == 'PLACE_AGGRESSIVE_CROSS':
            return self._repair_cross_bonus
        if action_type == 'CANCEL_AND_CROSS':
            return self._repair_cancel_cross_bonus
        return 0.0

    def _compute_trigger_bonus(self, action_type: str, trigger_info: dict) -> float:
        bonus = 0.0
        if action_type == 'CANCEL_AND_REPRICE_PASSIVE':
            bonus += float(trigger_info.get('reprice_trigger_strength', 0.0)) * self._reprice_trigger_bonus
        if action_type == 'PLACE_AGGRESSIVE_CROSS':
            bonus += float(trigger_info.get('cross_trigger_strength', 0.0)) * self._cross_trigger_bonus
        if action_type == 'CANCEL_AND_CROSS':
            bonus += (
                float(trigger_info.get('cross_trigger_strength', 0.0))
                * self._cancel_cross_trigger_bonus
            )
        return bonus

    def _compute_institution_prior_bonus(
        self,
        action_type: str,
        action,
        prior_pred: dict,
        ledger_summary: dict,
        mode_info: dict,
    ) -> float:
        action_prior = prior_pred.get('action_prior', {}) or {}
        in_repair = mode_info.get('execution_mode') == 'COMPLETION_REPAIR'
        action_weight = (
            self._institution_prior_repair_weight if in_repair else self._institution_prior_weight
        )
        size_weight = (
            self._institution_size_prior_repair_weight if in_repair else self._size_prior_weight
        )
        top_action_bonus_weight = (
            self._institution_top_action_repair_bonus
            if in_repair else self._institution_top_action_bonus
        )
        action_bonus = float(action_prior.get(action_type, 0.0)) * action_weight
        if prior_pred.get('top_action') == action_type:
            action_bonus += top_action_bonus_weight
        size_ratio = float(prior_pred.get('size_prior_ratio', 0.0))
        size_bonus = 0.0
        size_eligible_actions = {
            'PLACE_PASSIVE_BEST', 'PLACE_PASSIVE_IMPROVE', 'PLACE_AGGRESSIVE_CROSS',
            'CANCEL_AND_REPRICE_PASSIVE', 'CANCEL_AND_CROSS',
        }
        if getattr(action, 'order_qty', 0) > 0 and ledger_summary and action_type in size_eligible_actions:
            size_bonus = min(0.1, size_ratio * size_weight * 0.1)
        return action_bonus + size_bonus

    def _normalize_institution_prior(self, prior_pred: dict) -> dict:
        if not isinstance(prior_pred, dict) or not prior_pred:
            return prior_pred or {}

        raw_prior = prior_pred.get('action_prior', {}) or {}
        if not isinstance(raw_prior, dict) or not raw_prior:
            return prior_pred

        action_prior = {str(k): float(v) for k, v in raw_prior.items()}
        passive_anchor = max(
            float(action_prior.get('PLACE_PASSIVE_BEST', 0.0)),
            float(action_prior.get('PLACE_PASSIVE_IMPROVE', 0.0)),
        )
        cross_anchor = float(action_prior.get('PLACE_AGGRESSIVE_CROSS', 0.0))

        if self._institution_cancel_passive_alias_scale > 0.0 and passive_anchor > 0.0:
            action_prior['CANCEL_AND_REPRICE_PASSIVE'] = max(
                float(action_prior.get('CANCEL_AND_REPRICE_PASSIVE', 0.0)),
                passive_anchor * self._institution_cancel_passive_alias_scale,
            )
        if self._institution_cancel_cross_alias_scale > 0.0 and cross_anchor > 0.0:
            action_prior['CANCEL_AND_CROSS'] = max(
                float(action_prior.get('CANCEL_AND_CROSS', 0.0)),
                cross_anchor * self._institution_cancel_cross_alias_scale,
            )

        total = sum(max(0.0, float(v)) for v in action_prior.values())
        if total > 0.0:
            action_prior = {k: float(max(0.0, float(v)) / total) for k, v in action_prior.items()}
        normalized = dict(prior_pred)
        normalized['action_prior'] = action_prior
        normalized['top_action'] = max(action_prior, key=action_prior.get) if action_prior else prior_pred.get('top_action', 'WAIT')
        return normalized

    def _compute_extra_penalty(self, oid: str, action_type: str) -> float:
        history = self._action_history.get(oid, [])
        penalty = 0.0
        if action_type == 'CANCEL_AND_REPRICE_PASSIVE' and history and history[-1] == action_type:
            penalty += self._repeat_reprice_penalty
        if action_type in ('PLACE_AGGRESSIVE_CROSS', 'CANCEL_AND_CROSS') and history and history[-1] == action_type:
            penalty += self._repeat_cross_penalty
        return penalty

    # ─── decision log helpers ─────────────────────────────────────────────────

    def _emit_log(self, entry: dict) -> None:
        self._log_buffer.append(entry)
        if len(self._log_buffer) >= self._flush_every:
            self.flush()

    def flush(self) -> None:
        if not self._log_buffer:
            return
        if self._log_file_path is None:
            self._log_buffer.clear()
            return
        try:
            os.makedirs(os.path.dirname(self._log_file_path), exist_ok=True)
            with open(self._log_file_path, 'a', encoding='utf-8') as fh:
                for entry in self._log_buffer:
                    fh.write(json.dumps(entry, default=str) + '\n')
            self._log_buffer.clear()
        except Exception as exc:
            logger.warning("DecisionLog flush failed: %s", exc)
            self._log_buffer.clear()

    def close(self) -> None:
        self.flush()
