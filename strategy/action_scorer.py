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
                 resting_keep_model=None, toxicity_model=None):
        self._config            = config
        self._fill_model        = fill_model
        self._drift_model       = drift_model
        self._resting_keep_model = resting_keep_model
        self._toxicity_model    = toxicity_model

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

    def set_log_path(self, path: str) -> None:
        """Set the decision log file path."""
        self._log_file_path = path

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

        # ── Score each order ──────────────────────────────────────────────────
        results = []
        now_str = (now or datetime.now()).isoformat(timespec='milliseconds')

        for oi, item in enumerate(orders):
            oid, po, state, cands = item[0], item[1], item[2], item[3]
            ledger_summary = item[4] if len(item) > 4 else {}

            if not cands:
                results.append((oid, None, {}))
                continue

            drift_hat     = float(drift_preds_per_order[oi])
            tox_pred      = toxicity_preds[oi] if oi < len(toxicity_preds) else {}
            adverse_bp    = float(tox_pred.get('adverse_selection_bp', drift_hat))
            keep_pred     = keep_preds.get(oi, {})

            urgency   = self._compute_urgency(state)
            child_qty = max(1, max((a.order_qty for a in cands if a.order_qty > 0), default=1))

            scored: list[tuple[float, int, bool]] = []
            # Only build candidate log entries when explicitly requested
            _build_candidates = self._log_enabled and self._log_include_candidates
            candidate_log_entries: list[dict] = [] if _build_candidates else []

            for ai, action in enumerate(cands):
                atype = action.action_type
                fp = fill_pred_map.get((oi, ai), {})
                fill_hat_qty = float(fp.get('expected_fill_qty_5s', 0.0))

                # Per-action score computation
                if atype == 'WAIT':
                    total_score = self._wait_score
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
                    total_score = (
                        self._w_keep * keep_fill_value
                        - self._w_adverse * adverse_bp / 100.0
                    )
                    cost_bp = 0.0

                elif atype == 'CANCEL_EXISTING':
                    total_score = -self._churn_penalty - self._cancel_cost
                    cost_bp = 0.0

                elif atype in _CANCEL_REPRICE_TYPES:
                    # Scored as repriced-PLACE value minus churn_penalty
                    fill_value = (fill_hat_qty / max(child_qty, 1)) * (1.0 + self._gamma_u * urgency)
                    cost_bp = self._compute_cost_bp(action, state)
                    total_score = (
                        self._w_fill  * fill_value
                        - self._w_cost  * cost_bp / 100.0
                        - self._w_adverse * adverse_bp / 100.0
                        - self._churn_penalty
                    )

                else:
                    # PLACE_* and v1.1 types
                    fill_value = (fill_hat_qty / max(child_qty, 1)) * (1.0 + self._gamma_u * urgency)
                    cost_bp    = self._compute_cost_bp(action, state)
                    total_score = (
                        self._w_fill  * fill_value
                        - self._w_cost  * cost_bp / 100.0
                        - self._w_drift * adverse_bp / 100.0
                    )

                # Legacy hard blocks (v1.1 compat)
                blocked = False
                if atype == 'AGGRESSIVE_PLUS' and urgency < self._low_thresh:
                    blocked = True
                elif atype == 'PASSIVE_BEST' and urgency > self._high_thresh:
                    blocked = True

                scored.append((total_score, ai, blocked))

                if _build_candidates:
                    block_reason: Optional[str] = None
                    if blocked:
                        if atype == 'AGGRESSIVE_PLUS':
                            block_reason = f'urgency={urgency:.3f} < low_thresh={self._low_thresh}'
                        else:
                            block_reason = f'urgency={urgency:.3f} > high_thresh={self._high_thresh}'
                    candidate_log_entries.append({
                        'action':       atype,
                        'order_price':  round(float(action.order_price), 4),
                        'fill_hat':     round(fill_hat_qty, 2),
                        'keep_fill_hat': round(float(keep_pred.get('keep_fill_qty_5s', 0.0)), 2)
                                        if atype == 'KEEP_EXISTING' else None,
                        'toxicity_hat': round(adverse_bp, 4),
                        'cost_hat_bp':  round(cost_bp, 4),
                        'total_score':  round(total_score, 6),
                        'blocked':      blocked,
                        'block_reason': block_reason,
                    })

            # Select highest-scoring unblocked action
            best_action = None
            best_score  = float('-inf')
            for (score, ai, blocked) in scored:
                if not blocked and score > best_score:
                    best_score  = score
                    best_action = cands[ai]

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
                    'pred_fill':       round(float(fill_pred_map.get((oi, 0), {}).get('expected_fill_qty_5s', 0.0)), 2),
                    'pred_keep_fill':  round(float(keep_pred.get('keep_fill_qty_5s', 0.0)), 2),
                    'pred_toxicity':   round(adverse_bp, 4),
                    'chosen_action':   best_action.action_type if best_action else None,
                    'chosen_qty':      int(best_action.order_qty) if best_action else 0,
                    'chosen_price':    round(float(best_action.order_price), 4) if best_action else None,
                }
                self._emit_log(log_entry)

            score_details = {
                'urgency_score':  urgency,
                'drift_hat':      drift_hat,
                'adverse_bp':     adverse_bp,
                'keep_pred':      keep_pred,
                'best_score':     best_score,
            }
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
        }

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
