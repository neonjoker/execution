"""
ToxicityModel — predicts adverse selection / microprice drift.

Contract 7: ToxicityModel.predict_batch(states) -> list[dict]
Output: {'signed_microprice_drift_5s_bp', 'adverse_selection_bp'}
"""

from __future__ import annotations

import logging
import os

logger = logging.getLogger(__name__)

_ZERO_RESULT = {
    'signed_microprice_drift_5s_bp': 0.0,
    'adverse_selection_bp':          0.0,
}


class ToxicityModel:
    """
    XGBoost regressor for predicting adverse selection.
    Loads from a .pkl file.
    """

    def __init__(self, model_path: str) -> None:
        """Load model from .pkl file. Sets is_loaded = False if file not found."""
        self._path = model_path
        self._regressor = None
        self._feature_cols: list[str] = []
        self._loaded = False
        self._try_load()

    def _try_load(self) -> None:
        if not os.path.exists(self._path):
            logger.warning("ToxicityModel not loaded, file missing: %s", self._path)
            return
        try:
            import joblib
            data = joblib.load(self._path)
            self._regressor    = data.get('regressor') or data.get('reg_adverse')
            self._feature_cols = data.get('feature_columns', [])
            self._loaded = True
            logger.info("ToxicityModel loaded from %s (version=%s)",
                        self._path, data.get('version'))
        except Exception as exc:
            logger.warning("ToxicityModel load failed (%s): %s — using fallback zeros",
                           self._path, exc)

    @property
    def is_loaded(self) -> bool:
        return self._loaded

    def predict_batch(self, states: list[dict]) -> list[dict]:
        """
        Predict toxicity for each state dict.
        Returns list of {'signed_microprice_drift_5s_bp', 'adverse_selection_bp'}.
        If not loaded: returns list of zero-filled dicts (safe fallback).
        """
        if not self._loaded or not states:
            return [dict(_ZERO_RESULT) for _ in states]

        try:
            from models.feature_assembler import states_to_matrix

            mat = states_to_matrix(states, self._feature_cols) if self._feature_cols else \
                  __import__('numpy').zeros((len(states), 0), dtype='float64')

            preds = self._regressor.predict(mat)

            results = []
            for p in preds:
                p_float = float(p)
                results.append({
                    'signed_microprice_drift_5s_bp': p_float,
                    'adverse_selection_bp':          p_float,
                })
            return results

        except Exception as exc:
            logger.warning("ToxicityModel.predict_batch error: %s — returning zeros", exc)
            return [dict(_ZERO_RESULT) for _ in states]
