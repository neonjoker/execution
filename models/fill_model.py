"""
FillModel wrapper — loads a joblib-serialised dict with:
  { "classifier": XGBClassifier, "regressor": XGBRegressor,
    "feature_columns": List[str], "version": str, "trained_date": str }

Contract 3: predict_batch(states, actions) -> list[dict]
"""

from __future__ import annotations

import logging
import os
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from strategy.action_generator import Action

logger = logging.getLogger(__name__)

_ZERO_RESULT = {"fill_prob_5s": 0.0, "fill_ratio_5s": 0.0, "expected_fill_qty_5s": 0.0}


class FillModel:
    def __init__(self, model_path: str):
        self._path = model_path
        self._classifier  = None
        self._regressor   = None
        self._feature_cols: list[str] = []
        self._loaded = False
        self._try_load()

    def _try_load(self) -> None:
        if not os.path.exists(self._path):
            logger.warning("FillModel not loaded, file missing: %s", self._path)
            return
        try:
            import joblib
            data = joblib.load(self._path)
            self._classifier   = data['classifier']
            self._regressor    = data['regressor']
            self._feature_cols = data['feature_columns']
            self._loaded = True
            logger.info("FillModel loaded from %s (version=%s)", self._path, data.get('version'))
        except Exception as exc:
            logger.warning("FillModel load failed (%s): %s — using fallback zeros", self._path, exc)

    @property
    def is_loaded(self) -> bool:
        return self._loaded

    def predict_batch(self, states: list[dict], actions: list) -> list[dict]:
        """
        Returns one dict per (state, action) pair:
          { "fill_prob_5s": float, "fill_ratio_5s": float, "expected_fill_qty_5s": float }
        Graceful degradation: returns zeros if model not loaded.
        """
        if not self._loaded or not states:
            return [dict(_ZERO_RESULT) for _ in states]

        try:
            from models.feature_assembler import states_actions_to_matrix
            import numpy as np

            mat = states_actions_to_matrix(states, actions, self._feature_cols)

            probs  = self._classifier.predict_proba(mat)[:, 1].tolist()
            ratios = self._regressor.predict(mat).clip(0, 1).tolist()

            results = []
            for prob, ratio, action in zip(probs, ratios, actions):
                expected = prob * ratio * float(action.order_qty)
                results.append({
                    "fill_prob_5s":         float(prob),
                    "fill_ratio_5s":        float(ratio),
                    "expected_fill_qty_5s": float(expected),
                })
            return results

        except Exception as exc:
            logger.warning("FillModel.predict_batch error: %s — returning zeros", exc)
            return [dict(_ZERO_RESULT) for _ in states]
