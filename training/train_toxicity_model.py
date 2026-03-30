"""
Train ToxicityModel from toxicity_drift_v2 dataset.

CLI:
    python training/train_toxicity_model.py \
        --dataset-glob "training/datasets/toxicity_v2_*.parquet" \
        --output models/toxicity_model_v1.2.pkl

Validation (SC-011): top/bottom decile realized drift difference.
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
    'trade_date', 'symbol', 'parent_order_id', 'decision_ts',
    'adverse_selection_bp', 'signed_microprice_drift_5s_bp',
    'signed_mid_drift_5s_bp', 'signed_mid_drift_10s_bp',
}


def _numeric_feature_columns(df):
    cols = []
    dropped = []
    import pandas as pd
    for c in df.columns:
        if c in _EXCLUDE_COLS:
            continue
        dtype = df[c].dtype
        if pd.api.types.is_bool_dtype(dtype) or pd.api.types.is_numeric_dtype(dtype):
            cols.append(c)
        else:
            dropped.append(f"{c}:{dtype}")
    if dropped:
        logger.info("Dropping non-numeric toxicity features (%d): %s%s",
                    len(dropped), ", ".join(dropped[:10]), "..." if len(dropped) > 10 else "")
    return cols


def main():
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
    parser = argparse.ArgumentParser()
    parser.add_argument('--dataset-glob', required=True)
    parser.add_argument('--output', default='models/toxicity_model_v1.2.pkl')
    parser.add_argument('--sample-frac', type=float, default=0.15,
                        help='Fraction of rows to sample per file (default 0.15 to avoid OOM)')
    args = parser.parse_args()

    import pandas as pd
    import numpy as np
    from xgboost import XGBRegressor
    import joblib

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

    # Date-chronological split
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
    X_test  = X.iloc[val_end:]
    y_train = df.iloc[:train_end]['adverse_selection_bp'].fillna(0.0)

    reg = XGBRegressor(n_estimators=300, max_depth=5, learning_rate=0.05,
                        n_jobs=-1, random_state=42)
    reg.fit(X_train, y_train)

    # Validation: SC-011 — top/bottom decile drift difference
    if len(X_test) > 0:
        y_test = df.iloc[val_end:]['adverse_selection_bp'].fillna(0.0).values
        preds  = reg.predict(X_test)

        d10 = np.percentile(preds, 10)
        d90 = np.percentile(preds, 90)
        low_mask  = preds <= d10
        high_mask = preds >= d90

        if low_mask.sum() > 0 and high_mask.sum() > 0:
            low_realized  = float(y_test[low_mask].mean())
            high_realized = float(y_test[high_mask].mean())
            diff = high_realized - low_realized
            print(f"\nSC-011 Decile Drift Difference:")
            print(f"  Bottom decile realized adverse_selection_bp: {low_realized:.4f}")
            print(f"  Top    decile realized adverse_selection_bp: {high_realized:.4f}")
            print(f"  Difference: {diff:.4f}")
            if diff > 0:
                print("  [PASS] SC-011: Top decile has higher realized adverse selection")
            else:
                print("  [FAIL] SC-011: No decile discrimination detected")

    output = args.output if os.path.isabs(args.output) else os.path.join(_BASE, args.output)
    os.makedirs(os.path.dirname(output), exist_ok=True)
    joblib.dump({
        'regressor':       reg,
        'feature_columns': feature_cols,
        'version':         'v1.2',
        'trained_date':    pd.Timestamp.now().strftime('%Y-%m-%d'),
    }, output)
    print(f"\nModel saved to {output}")


if __name__ == '__main__':
    main()
