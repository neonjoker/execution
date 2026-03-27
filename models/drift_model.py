"""
DriftModel wrapper — loads a joblib-serialised dict with:
  { "regressor": XGBRegressor, "feature_columns": List[str],
    "version": str, "trained_date": str }

Contract 4: predict_batch(states) -> list[float]
"""

from __future__ import annotations

import logging
import os

logger = logging.getLogger(__name__)


class DriftModel:
    def __init__(self, model_path: str):
        self._path = model_path
        self._regressor    = None
        self._feature_cols: list[str] = []
        self._loaded = False
        self._try_load()

    def _try_load(self) -> None:
        if not os.path.exists(self._path):
            logger.warning("DriftModel not loaded, file missing: %s", self._path)
            return
        try:
            import joblib
            data = joblib.load(self._path)
            self._regressor    = data['regressor']
            self._feature_cols = data['feature_columns']
            self._loaded = True
            logger.info("DriftModel loaded from %s (version=%s)", self._path, data.get('version'))
        except Exception as exc:
            logger.warning("DriftModel load failed (%s): %s — using fallback zeros", self._path, exc)

    @property
    def is_loaded(self) -> bool:
        return self._loaded

    def predict_batch(self, states: list[dict]) -> list[float]:
        """
        Returns signed_drift_10s_bp per state.
        Positive = adverse drift (price moving against parent order direction).
        Graceful degradation: returns zeros if model not loaded.
        """
        if not self._loaded or not states:
            return [0.0] * len(states)

        try:
            from models.feature_assembler import states_to_matrix
            import xgboost as xgb

            mat = states_to_matrix(states, self._feature_cols)

            # Handle both XGBRegressor and Booster (from xgb.train())
            if hasattr(self._regressor, 'predict') and hasattr(self._regressor, 'fit'):
                # XGBRegressor sklearn API
                preds = self._regressor.predict(mat).tolist()
            else:
                # Booster (xgb.train() API) - needs DMatrix
                dtest = xgb.DMatrix(mat, feature_names=self._feature_cols)
                preds = self._regressor.predict(dtest).tolist()

            return [float(p) for p in preds]

        except Exception as exc:
            logger.warning("DriftModel.predict_batch error: %s — returning zeros", exc)
            return [0.0] * len(states)
