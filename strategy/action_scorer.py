"""
ActionScorer — scores candidate actions per parent order and selects the best.

Contract 5: ActionScorer.score_and_select_batch(orders) -> list[tuple]

Also handles decision log writing (buffered jsonl).
"""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime
from typing import Optional

logger = logging.getLogger(__name__)

_EPS = 1e-8


class ActionScorer:
    """
    Batch scoring across all parent orders needing decisions.
    Selects highest-scoring unblocked action per order.
    Emits decision log entries internally.
    """

    def __init__(self, config: dict, fill_model, drift_model):
        self._config      = config
        self._fill_model  = fill_model
        self._drift_model = drift_model

        # Scoring weights
        self._w_fill      = float(config.get('w_fill',  1.2))
        self._w_cost      = float(config.get('w_cost',  0.8))
        self._w_drift     = float(config.get('w_drift', 0.6))
        self._gamma_u     = float(config.get('gamma_urgency', 1.0))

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
        }

        # Decision log
        self._log_enabled  = bool(config.get('decision_log_enabled', True))
        self._flush_every  = int(config.get('decision_log_flush_every', 100))
        self._log_buffer: list[dict] = []
        self._log_file_path: Optional[str] = None
        self._log_fh = None

    def set_log_path(self, path: str) -> None:
        """Set the decision log file path (call from twap_strategy.__init__)."""
        self._log_file_path = path

    def score_and_select_batch(
        self,
        orders: list[tuple],
        # each tuple: (oid, po, state, candidate_actions)
    ) -> list[tuple]:
        """
        Returns list of (oid, chosen_action_or_None, score_details).
        chosen_action is None if all actions blocked or candidates empty.
        """
        if not orders:
            return []

        # ── Flatten for batch inference ──────────────────────────────────────
        # Drift is state-only: one prediction per order
        states_for_drift = [state for _, _, state, _ in orders]
        drift_preds_per_order = self._drift_model.predict_batch(states_for_drift)

        # Fill is (state, action): one prediction per (order × action)
        states_flat: list[dict] = []
        actions_flat: list     = []
        order_action_map: list[tuple[int, int]] = []  # (order_idx, action_idx)
        for oi, (_, _, state, cands) in enumerate(orders):
            for ai, action in enumerate(cands):
                states_flat.append(state)
                actions_flat.append(action)
                order_action_map.append((oi, ai))

        fill_preds_flat = self._fill_model.predict_batch(states_flat, actions_flat)

        # Reassemble per-order
        fill_preds_per_order: list[list[dict]] = [[] for _ in orders]
        for flat_idx, (oi, _) in enumerate(order_action_map):
            fill_preds_per_order[oi].append(fill_preds_flat[flat_idx])

        # ── Score each order ──────────────────────────────────────────────────
        results = []
        now_str = datetime.now().isoformat(timespec='milliseconds')

        for oi, (oid, po, state, cands) in enumerate(orders):
            if not cands:
                results.append((oid, None, {}))
                continue

            drift_hat = float(drift_preds_per_order[oi])
            urgency   = self._compute_urgency(state)
            child_qty = cands[0].order_qty

            candidate_log_entries = []
            scored: list[tuple[float, int]] = []  # (score, action_idx)

            for ai, action in enumerate(cands):
                fp = fill_preds_per_order[oi][ai] if ai < len(fill_preds_per_order[oi]) else {}
                fill_hat_qty = float(fp.get('expected_fill_qty_5s', 0.0))
                cost_bp      = self._compute_cost_bp(action, state)
                adverse      = max(0.0, drift_hat) * self._aggr_mult.get(action.action_type, 1.0)

                fill_value = (fill_hat_qty / max(child_qty, 1)) * (1.0 + self._gamma_u * urgency)
                total_score = (
                    self._w_fill  * fill_value
                    - self._w_cost  * cost_bp / 100.0   # convert bp to ratio scale
                    - self._w_drift * adverse / 100.0
                )

                # Hard blocks
                blocked = False
                if action.action_type == 'AGGRESSIVE_PLUS' and urgency < self._low_thresh:
                    blocked = True
                if action.action_type == 'PASSIVE_BEST' and urgency > self._high_thresh:
                    blocked = True

                scored.append((total_score, ai, blocked))

                candidate_log_entries.append({
                    'action':       action.action_type,
                    'order_price':  round(float(action.order_price), 4),
                    'fill_hat':     round(fill_hat_qty, 2),
                    'drift_hat':    round(drift_hat, 4),
                    'cost_hat_bp':  round(cost_bp, 4),
                    'total_score':  round(total_score, 6),
                    'blocked':      blocked,
                })

            # Select highest-scoring unblocked action
            best_action = None
            best_score  = float('-inf')
            best_ai     = -1
            for (score, ai, blocked) in scored:
                if not blocked and score > best_score:
                    best_score  = score
                    best_ai     = ai
                    best_action = cands[ai]

            # State summary (T017)
            state_summary = self._extract_state_summary(state, urgency)

            # Decision log
            if self._log_enabled:
                log_entry = {
                    'ts':              now_str,
                    'trade_date':      getattr(po, 'date_str', ''),
                    'symbol':          po.symbol,
                    'parent_order_id': oid,
                    'state_summary':   state_summary,
                    'child_qty':       int(child_qty),
                    'candidates':      candidate_log_entries,
                    'chosen_action':   best_action.action_type if best_action else None,
                    'chosen_price':    round(float(best_action.order_price), 4) if best_action else None,
                }
                self._emit_log(log_entry)

            score_details = {
                'urgency_score': urgency,
                'drift_hat':     drift_hat,
                'best_score':    best_score,
            }
            results.append((oid, best_action, score_details))

        return results

    # ─── scoring helpers ─────────────────────────────────────────────────────

    def _compute_urgency(self, state: dict) -> float:
        """
        urgency_score = w_u * urgency + w_l * schedule_lag + w_t * tail_proximity
        where:
          urgency        = 1 - completion_ratio (how far from done)
          schedule_lag   = max(0, -schedule_gap_ratio)  (falling behind)
          tail_proximity = 1 - time_ratio  (inverted: high = near end)
        """
        completion_ratio   = float(state.get('completion_ratio',  0.0))
        schedule_gap_ratio = float(state.get('schedule_gap_ratio', 0.0))
        time_ratio         = float(state.get('time_ratio',         0.0))

        urgency       = max(0.0, 1.0 - completion_ratio)
        schedule_lag  = max(0.0, -schedule_gap_ratio)
        tail_proximity = max(0.0, 1.0 - time_ratio)

        return (self._w_urgency      * urgency
                + self._w_schedule_lag  * schedule_lag
                + self._w_tail * tail_proximity)

    def _compute_cost_bp(self, action, state: dict) -> float:
        """
        Instant cost formula (bp):
          AGGRESSIVE: alpha_impact * spread_bp * aggr_mult
          PASSIVE:    c_passive * spread_bp
        """
        spread_bp  = float(state.get('spread_bp', 5.0))
        atype      = action.action_type
        aggr_mult  = self._aggr_mult.get(atype, 1.0)

        if atype in ('AGGRESSIVE_CROSS', 'AGGRESSIVE_PLUS'):
            return self._alpha_impact * spread_bp * aggr_mult
        else:
            return self._c_passive * spread_bp * aggr_mult

    @staticmethod
    def _extract_state_summary(state: dict, urgency_score: float) -> dict:
        """Extract state summary fields for decision log (T017)."""
        return {
            'completion_ratio':   round(float(state.get('completion_ratio',  0.0)), 4),
            'schedule_gap_ratio': round(float(state.get('schedule_gap_ratio', 0.0)), 4),
            'time_ratio':         round(float(state.get('time_ratio',         0.0)), 4),
            'urgency_score':      round(float(urgency_score),                       4),
            'spread_bp':          round(float(state.get('spread_bp',           0.0)), 4),
            'imb_l1':             round(float(state.get('imb_l1',              0.0)), 4),
            'ret_10s':            round(float(state.get('ret_10s',             0.0)), 4),
        }

    # ─── decision log helpers ─────────────────────────────────────────────────

    def _emit_log(self, entry: dict) -> None:
        self._log_buffer.append(entry)
        if len(self._log_buffer) >= self._flush_every:
            self.flush()

    def flush(self) -> None:
        """Flush buffered log entries to disk."""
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
