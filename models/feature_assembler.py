"""
FeatureAssembler — numpy-first feature matrix construction.

Replaces:
    pd.DataFrame(rows).reindex(columns=feature_cols, fill_value=0.0)

with direct numpy array construction, avoiding DataFrame/Series overhead.

Public API:
    states_to_matrix(states, feature_cols)        -> np.ndarray  (n, m)
    states_actions_to_matrix(states, actions, feature_cols) -> np.ndarray  (n, m)
"""
from __future__ import annotations

import numpy as np

# Encoding for FillModel's action_type column (must match training)
_ACTION_TYPE_MAP: dict[str, int] = {
    'PASSIVE_BEST':              0,
    'PASSIVE_IMPROVE':           1,
    'AGGRESSIVE_CROSS':          2,
    'AGGRESSIVE_PLUS':           3,
    # v1.2 aliases
    'PLACE_PASSIVE_BEST':        0,
    'PLACE_PASSIVE_IMPROVE':     1,
    'PLACE_AGGRESSIVE_CROSS':    2,
    'CANCEL_AND_REPRICE_PASSIVE': 1,
    'CANCEL_AND_CROSS':          2,
}


def states_to_matrix(states: list[dict], feature_cols: list[str]) -> np.ndarray:
    """
    Convert list of state dicts to float64 numpy matrix (n_states × n_features).
    Missing columns default to 0.0.

    Equivalent to pd.DataFrame(states).reindex(columns=feature_cols, fill_value=0.0)
    but avoids DataFrame/Index construction overhead.
    """
    n = len(states)
    m = len(feature_cols)
    out = np.zeros((n, m), dtype=np.float64)
    col_idx: dict[str, int] = {col: i for i, col in enumerate(feature_cols)}
    for r, state in enumerate(states):
        for key, val in state.items():
            ci = col_idx.get(key)
            if ci is not None:
                try:
                    out[r, ci] = val
                except (TypeError, ValueError):
                    pass
    return out


def states_actions_to_matrix(
    states: list[dict],
    actions: list,
    feature_cols: list[str],
) -> np.ndarray:
    """
    For FillModel: merge state fields + action fields into a single matrix.

    Action fields recognised:
        action_type (encoded to int), order_price, order_qty,
        price_minus_bid1_ticks, price_minus_ask1_ticks, wait_horizon_sec.

    Missing columns default to 0.0.
    """
    n = len(states)
    m = len(feature_cols)
    out = np.zeros((n, m), dtype=np.float64)
    col_idx: dict[str, int] = {col: i for i, col in enumerate(feature_cols)}

    # Pre-resolve action column indices (None = column not in feature_cols)
    _ci_atype  = col_idx.get('action_type')
    _ci_price  = col_idx.get('order_price')
    _ci_qty    = col_idx.get('order_qty')
    _ci_bid_tk = col_idx.get('price_minus_bid1_ticks')
    _ci_ask_tk = col_idx.get('price_minus_ask1_ticks')
    _ci_hz     = col_idx.get('wait_horizon_sec')

    for r, (state, action) in enumerate(zip(states, actions)):
        # State fields
        for key, val in state.items():
            ci = col_idx.get(key)
            if ci is not None:
                try:
                    out[r, ci] = val
                except (TypeError, ValueError):
                    pass
        # Action fields
        if _ci_atype is not None:
            out[r, _ci_atype] = float(_ACTION_TYPE_MAP.get(action.action_type, 0))
        if _ci_price is not None:
            out[r, _ci_price] = float(action.order_price)
        if _ci_qty is not None:
            out[r, _ci_qty] = float(action.order_qty)
        if _ci_bid_tk is not None:
            out[r, _ci_bid_tk] = float(action.price_minus_bid1_ticks)
        if _ci_ask_tk is not None:
            out[r, _ci_ask_tk] = float(action.price_minus_ask1_ticks)
        if _ci_hz is not None:
            out[r, _ci_hz] = float(action.wait_horizon_sec)

    return out
