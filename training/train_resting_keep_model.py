"""
Train RestingOrderKeepModel from resting_order_keep_value dataset.

CLI:
    python training/train_resting_keep_model.py \
        --dataset-glob "training/datasets/resting_keep_*.parquet" \
        --output models/resting_keep_model_v1.2.pkl

Trains:
  - XGBoost classifier for keep_fill_prob_5s (and 3s)
  - XGBoost regressor for keep_fill_qty_5s (and 3s)
Validation (SC-010): top/bottom quartile keep_fill_prob_5s discrimination.
"""

import os
import sys
import glob
import argparse
import logging
import gc

_BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _BASE)

logger = logging.getLogger(__name__)

_EXCLUDE_COLS = {
    'trade_date', 'symbol', 'parent_order_id', 'child_order_id', 'observation_ts',
    'keep_fill_prob_3s', 'keep_fill_qty_3s', 'keep_fill_prob_5s', 'keep_fill_qty_5s',
}


def _numeric_feature_columns(df):
    cols = []
    dropped = []
    import pandas as pd
    import numpy as np
    for c in df.columns:
        if c in _EXCLUDE_COLS:
            continue
        dtype = df[c].dtype
        if pd.api.types.is_bool_dtype(dtype) or pd.api.types.is_numeric_dtype(dtype):
            cols.append(c)
        else:
            dropped.append(f"{c}:{dtype}")
    if dropped:
        logger.info("Dropping non-numeric resting_keep features (%d): %s%s",
                    len(dropped), ", ".join(dropped[:10]), "..." if len(dropped) > 10 else "")
    return cols


def main():
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
    parser = argparse.ArgumentParser()
    parser.add_argument('--dataset-glob', required=True)
    parser.add_argument('--output', default='models/resting_keep_model_v1.2.pkl')
    parser.add_argument('--sample-frac', type=float, default=0.15,
                        help='Fraction of rows to sample per file (default 0.15 to avoid OOM)')
    args = parser.parse_args()

    import pandas as pd
    import numpy as np
    from xgboost import XGBClassifier, XGBRegressor
    import joblib

    # Load all matching parquet files
    pattern = args.dataset_glob if os.path.isabs(args.dataset_glob) else \
              os.path.join(_BASE, args.dataset_glob)
    files = sorted(glob.glob(pattern))
    if not files:
        print(f"No files found: {pattern}")
        sys.exit(1)

    dfs = []
    for f in files:
        _df = pd.read_parquet(f)
        if args.sample_frac < 1.0:
            _df = _df.sample(frac=args.sample_frac, random_state=42)
        dfs.append(_df)
        del _df
        gc.collect()
    df = pd.concat(dfs, ignore_index=True)
    print(f"Loaded {len(df)} rows from {len(files)} files")

    # Date-chronological split (no random shuffle)
    df = df.sort_values('trade_date').reset_index(drop=True)
    n = len(df)
    train_end = int(n * 0.7)
    val_end   = int(n * 0.85)

    feature_cols = _numeric_feature_columns(df)
    X = df[feature_cols].copy()
    for col in feature_cols:
        if X[col].dtype == bool:
            X[col] = X[col].astype('int8')
    X = X.fillna(0.0)
    X_train = X.iloc[:train_end]
    X_val   = X.iloc[train_end:val_end]
    X_test  = X.iloc[val_end:]

    y_prob_5s_train = (df.iloc[:train_end]['keep_fill_prob_5s'] > 0).astype(int)
    y_qty_5s_train  = df.iloc[:train_end]['keep_fill_qty_5s'].fillna(0.0)
    y_prob_3s_train = (df.iloc[:train_end]['keep_fill_prob_3s'] > 0).astype(int)
    y_qty_3s_train  = df.iloc[:train_end]['keep_fill_qty_3s'].fillna(0.0)

    # Train classifiers
    clf_5s = XGBClassifier(n_estimators=200, max_depth=5, learning_rate=0.05,
                            use_label_encoder=False, eval_metric='logloss',
                            n_jobs=-1, random_state=42)
    clf_5s.fit(X_train, y_prob_5s_train)

    clf_3s = XGBClassifier(n_estimators=200, max_depth=5, learning_rate=0.05,
                            use_label_encoder=False, eval_metric='logloss',
                            n_jobs=-1, random_state=42)
    clf_3s.fit(X_train, y_prob_3s_train)

    # Train regressors
    reg_5s = XGBRegressor(n_estimators=200, max_depth=5, learning_rate=0.05,
                           n_jobs=-1, random_state=42)
    reg_5s.fit(X_train, y_qty_5s_train)

    reg_3s = XGBRegressor(n_estimators=200, max_depth=5, learning_rate=0.05,
                           n_jobs=-1, random_state=42)
    reg_3s.fit(X_train, y_qty_3s_train)

    # Validation: SC-010 — quartile discrimination on held-out test
    if len(X_test) > 0:
        y_test_qty5 = df.iloc[val_end:]['keep_fill_qty_5s'].fillna(0.0).values
        prob_test = clf_5s.predict_proba(X_test)[:, 1]

        q25 = np.percentile(prob_test, 25)
        q75 = np.percentile(prob_test, 75)
        low_mask  = prob_test <= q25
        high_mask = prob_test >= q75

        if low_mask.sum() > 0 and high_mask.sum() > 0:
            low_mean  = float(y_test_qty5[low_mask].mean())
            high_mean = float(y_test_qty5[high_mask].mean())
            discrimination = high_mean - low_mean
            print(f"\nSC-010 Quartile Discrimination:")
            print(f"  Bottom quartile mean keep_fill_qty_5s: {low_mean:.2f}")
            print(f"  Top    quartile mean keep_fill_qty_5s: {high_mean:.2f}")
            print(f"  Discrimination: {discrimination:.2f}")
            if discrimination > 0:
                print("  [PASS] SC-010: Top > Bottom quartile")
            else:
                print("  [FAIL] SC-010: No discrimination detected")

    # Save model
    output = args.output if os.path.isabs(args.output) else os.path.join(_BASE, args.output)
    os.makedirs(os.path.dirname(output), exist_ok=True)
    joblib.dump({
        'clf_prob_5s':    clf_5s,
        'reg_qty_5s':     reg_5s,
        'clf_prob_3s':    clf_3s,
        'reg_qty_3s':     reg_3s,
        'feature_columns': feature_cols,
        'version':        'v1.2',
        'trained_date':   pd.Timestamp.now().strftime('%Y-%m-%d'),
    }, output)
    print(f"\nModel saved to {output}")


if __name__ == '__main__':
    main()
