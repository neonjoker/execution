from __future__ import annotations

import logging
import os

logger = logging.getLogger(__name__)

_DEFAULT_ACTIONS = [
    "WAIT",
    "PLACE_PASSIVE_BEST",
    "PLACE_PASSIVE_IMPROVE",
    "PLACE_AGGRESSIVE_CROSS",
    "KEEP_EXISTING",
    "CANCEL_EXISTING",
    "CANCEL_AND_REPRICE_PASSIVE",
    "CANCEL_AND_CROSS",
]


class InstitutionPolicyPrior:
    def __init__(self, action_model_path: str, size_model_path: str | None = None) -> None:
        self._action_path = action_model_path
        self._size_path = size_model_path or action_model_path
        self._action_model = None
        self._size_model = None
        self._feature_cols: list[str] = []
        self._action_labels = list(_DEFAULT_ACTIONS)
        self._loaded = False
        self._try_load()

    def _try_load(self) -> None:
        if not os.path.exists(self._action_path):
            logger.warning("InstitutionPolicyPrior not loaded, file missing: %s", self._action_path)
            return
        try:
            import joblib

            data = joblib.load(self._action_path)
            self._action_model = data.get("action_model") or data.get("classifier") or data.get("model")
            self._size_model = data.get("size_model") or data.get("regressor")
            self._feature_cols = data.get("feature_columns", [])
            self._action_labels = data.get("action_labels", list(_DEFAULT_ACTIONS))
            self._loaded = self._action_model is not None
        except Exception as exc:
            logger.warning("InstitutionPolicyPrior load failed (%s): %s", self._action_path, exc)

    @property
    def is_loaded(self) -> bool:
        return self._loaded

    def predict_batch(self, states: list[dict]) -> list[dict]:
        if not states:
            return []
        if not self._loaded:
            return [self._neutral_result() for _ in states]

        try:
            from models.feature_assembler import states_to_matrix
            import numpy as np

            mat = states_to_matrix(states, self._feature_cols) if self._feature_cols else np.zeros((len(states), 0))
            if hasattr(self._action_model, "predict_proba"):
                prob_mat = self._action_model.predict_proba(mat)
            else:
                prob_mat = None
            size_preds = self._size_model.predict(mat).tolist() if self._size_model is not None else [0.0] * len(states)

            results = []
            for idx in range(len(states)):
                if prob_mat is None:
                    action_prior = {label: (1.0 / len(self._action_labels)) for label in self._action_labels}
                else:
                    row = prob_mat[idx]
                    action_prior = {
                        label: float(row[i]) if i < len(row) else 0.0
                        for i, label in enumerate(self._action_labels)
                    }
                for label in _DEFAULT_ACTIONS:
                    action_prior.setdefault(label, 0.0)
                total = sum(action_prior.values())
                if total > 0:
                    action_prior = {k: float(v / total) for k, v in action_prior.items()}
                top_action = max(action_prior, key=action_prior.get) if action_prior else "WAIT"
                size_ratio = max(0.0, min(2.0, float(size_preds[idx])))
                results.append({
                    "action_prior": action_prior,
                    "top_action": top_action,
                    "size_prior_ratio": size_ratio,
                })
            return results
        except Exception as exc:
            logger.warning("InstitutionPolicyPrior.predict_batch error: %s", exc)
            return [self._neutral_result() for _ in states]

    @staticmethod
    def _neutral_result() -> dict:
        action_prior = {label: (1.0 / len(_DEFAULT_ACTIONS)) for label in _DEFAULT_ACTIONS}
        return {
            "action_prior": action_prior,
            "top_action": "WAIT",
            "size_prior_ratio": 0.0,
        }
