"""
RestingOrderKeepModel — predicts fill probability and fill quantity for resting orders.

Contract 6: RestingOrderKeepModel.predict_batch(states) -> list[dict]
Input: state dicts including resting-order fields (data-model.md §3e)
Output: {'keep_fill_prob_5s', 'keep_fill_qty_5s', 'keep_fill_prob_3s', 'keep_fill_qty_3s'}
"""

from __future__ import annotations

import logging
import os

logger = logging.getLogger(__name__)

_ZERO_RESULT = {
    'keep_fill_prob_5s': 0.0,
    'keep_fill_qty_5s':  0.0,
    'keep_fill_prob_3s': 0.0,
    'keep_fill_qty_3s':  0.0,
}


class RestingOrderKeepModel:
    """
    XGBoost-based model for predicting resting order fill value.
    Loads combined classifier + regressor from a .pkl file.
    """

    def __init__(self, model_path: str) -> None:
        """Load model from .pkl file. Sets is_loaded = False if file not found."""
        self._path = model_path
        self._clf_5s = None      # classifier for keep_fill_prob_5s
        self._reg_5s = None      # regressor for keep_fill_qty_5s
        self._clf_3s = None      # classifier for keep_fill_prob_3s
        self._reg_3s = None      # regressor for keep_fill_qty_3s
        self._feature_cols: list[str] = []
        self._loaded = False
        self._try_load()

    def _try_load(self) -> None:
        if not os.path.exists(self._path):
            logger.warning("RestingOrderKeepModel not loaded, file missing: %s", self._path)
            return
        try:
            import joblib
            data = joblib.load(self._path)
            self._clf_5s = data.get('clf_prob_5s') or data.get('classifier_5s')
            self._reg_5s = data.get('reg_qty_5s') or data.get('regressor_5s')
            self._clf_3s = data.get('clf_prob_3s') or data.get('classifier_3s')
            self._reg_3s = data.get('reg_qty_3s') or data.get('regressor_3s')
            self._feature_cols = data.get('feature_columns', [])
            self._loaded = True
            logger.info("RestingOrderKeepModel loaded from %s (version=%s)",
                        self._path, data.get('version'))
        except Exception as exc:
            logger.warning("RestingOrderKeepModel load failed (%s): %s — using fallback zeros",
                           self._path, exc)

    @property
    def is_loaded(self) -> bool:
        return self._loaded

    def predict_batch(self, states: list[dict]) -> list[dict]:
        """
        Predict keep-fill value for each state dict.
        Returns list of {'keep_fill_prob_5s', 'keep_fill_qty_5s',
                         'keep_fill_prob_3s', 'keep_fill_qty_3s'}.
        If not loaded: returns list of zero-filled dicts.
        """
        if not self._loaded or not states:
            return [dict(_ZERO_RESULT) for _ in states]

        try:
            from models.feature_assembler import states_to_matrix

            mat = states_to_matrix(states, self._feature_cols) if self._feature_cols else \
                  __import__('numpy').zeros((len(states), 0), dtype='float64')

            # True batch predictions (A1: call once per model, not per row)
            probs_5s = self._clf_5s.predict_proba(mat)[:, 1].tolist() if self._clf_5s else [0.0] * len(states)
            qtys_5s  = [max(0.0, x) for x in self._reg_5s.predict(mat).tolist()] if self._reg_5s else [0.0] * len(states)
            probs_3s = self._clf_3s.predict_proba(mat)[:, 1].tolist() if self._clf_3s else [0.0] * len(states)
            qtys_3s  = [max(0.0, x) for x in self._reg_3s.predict(mat).tolist()] if self._reg_3s else [0.0] * len(states)

            return [
                {
                    'keep_fill_prob_5s': float(probs_5s[i]),
                    'keep_fill_qty_5s':  float(qtys_5s[i]),
                    'keep_fill_prob_3s': float(probs_3s[i]),
                    'keep_fill_qty_3s':  float(qtys_3s[i]),
                }
                for i in range(len(states))
            ]

        except Exception as exc:
            logger.warning("RestingOrderKeepModel.predict_batch error: %s — returning zeros", exc)
            return [dict(_ZERO_RESULT) for _ in states]
