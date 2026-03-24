"""
Train Drift model (regressor) from drift datasets.

Usage:
    python training/train_drift_model.py \
        --dataset-glob "training/datasets/drift_dataset_*.parquet" \
        --output models/drift_model_v1.1.pkl

Evaluation metrics printed to stdout.
"""

import sys
import os
import argparse
import glob
from datetime import datetime

import pandas as pd
import numpy as np

_BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _BASE)


_LABEL       = 'signed_drift_10s_bp'
_DROP_COLS   = {'trade_date', 'symbol', 'parent_order_id', 'decision_time',
                'mid_t0', 'mid_t10', 'signed_drift_10s_bp',
                # fill-dataset-only columns
                'child_order_id', 'fill_qty_5s', 'fill_prob_5s', 'fill_ratio_5s',
                'is_aggressive', 'action_type', 'order_price', 'order_qty',
                'price_minus_bid1_ticks', 'price_minus_ask1_ticks', 'wait_horizon_sec'}


def load_datasets(pattern: str) -> pd.DataFrame:
    files = sorted(glob.glob(pattern))
    if not files:
        raise FileNotFoundError(f"No parquet files found matching: {pattern}")
    print(f"[TrainDrift] Loading {len(files)} dataset file(s)...")
    dfs = [pd.read_parquet(f) for f in files]
    df  = pd.concat(dfs, ignore_index=True)
    print(f"  Total rows: {len(df)}")
    return df


def date_split(df: pd.DataFrame, train_frac=0.70, valid_frac=0.15):
    dates = sorted(df['trade_date'].unique())
    n = len(dates)
    n_train = max(1, int(n * train_frac))
    n_valid = max(1, int(n * valid_frac))

    train_dates = dates[:n_train]
    valid_dates = dates[n_train:n_train + n_valid]
    test_dates  = dates[n_train + n_valid:]

    if not test_dates:
        test_dates = valid_dates[-1:]
        valid_dates = valid_dates[:-1] or train_dates[-1:]

    return (
        df[df['trade_date'].isin(train_dates)],
        df[df['trade_date'].isin(valid_dates)],
        df[df['trade_date'].isin(test_dates)],
    )


def get_feature_cols(df: pd.DataFrame) -> list[str]:
    return [c for c in df.columns if c not in _DROP_COLS]


def train_drift_model(dataset_glob: str, output_path: str) -> None:
    from xgboost import XGBRegressor
    from sklearn.metrics import mean_absolute_error
    import joblib

    df = load_datasets(dataset_glob)
    df = df.dropna(subset=[_LABEL])

    train_df, valid_df, test_df = date_split(df)
    print(f"  Split: train={len(train_df)}, valid={len(valid_df)}, test={len(test_df)}")

    feature_cols = get_feature_cols(df)
    print(f"  Feature columns ({len(feature_cols)}): {feature_cols[:10]}...")

    X_train, y_train = train_df[feature_cols], train_df[_LABEL]
    X_valid, y_valid = valid_df[feature_cols], valid_df[_LABEL]
    X_test,  y_test  = test_df[feature_cols],  test_df[_LABEL]

    print("[TrainDrift] Training XGBRegressor (signed_drift_10s_bp)...")
    reg = XGBRegressor(
        n_estimators=300, max_depth=5, learning_rate=0.05,
        subsample=0.8, colsample_bytree=0.8,
        random_state=42,
    )
    reg.fit(X_train, y_train,
            eval_set=[(X_valid, y_valid)],
            verbose=50)

    preds_test = reg.predict(X_test)
    mae = mean_absolute_error(y_test, preds_test)

    # Sign accuracy: fraction of correct sign predictions
    sign_acc = np.mean(np.sign(preds_test) == np.sign(y_test))

    # Top-bottom-quartile spread: mean pred in top quartile vs bottom quartile of y_test
    q75 = np.percentile(y_test, 75)
    q25 = np.percentile(y_test, 25)
    top_mask = y_test >= q75
    bot_mask = y_test <= q25
    top_mean_pred = float(preds_test[top_mask].mean()) if top_mask.any() else float('nan')
    bot_mean_pred = float(preds_test[bot_mask].mean()) if bot_mask.any() else float('nan')
    tb_spread = top_mean_pred - bot_mean_pred

    print(f"  [Test] Regressor — MAE={mae:.4f}  SignAcc={sign_acc:.4f}  "
          f"TopBotSpread={tb_spread:.4f}")

    # ── Save ─────────────────────────────────────────────────────────────────
    os.makedirs(os.path.dirname(output_path) or '.', exist_ok=True)
    model_dict = {
        'regressor':       reg,
        'feature_columns': feature_cols,
        'version':         'v1.1',
        'trained_date':    datetime.today().strftime('%Y-%m-%d'),
    }
    import joblib
    joblib.dump(model_dict, output_path)
    print(f"[TrainDrift] Model saved to {output_path}")


def main():
    parser = argparse.ArgumentParser(description='Train drift model')
    parser.add_argument('--dataset-glob', default='training/datasets/drift_dataset_*.parquet')
    parser.add_argument('--output',       default='models/drift_model_v1.1.pkl')
    args = parser.parse_args()

    glob_path   = args.dataset_glob
    output_path = args.output
    if not os.path.isabs(glob_path):
        glob_path = os.path.join(_BASE, glob_path)
    if not os.path.isabs(output_path):
        output_path = os.path.join(_BASE, output_path)

    train_drift_model(glob_path, output_path)


if __name__ == '__main__':
    main()
