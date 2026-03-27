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
    # Load one file at a time to avoid memory spike from pd.concat
    dfs = []
    for f in files:
        df = pd.read_parquet(f)
        dfs.append(df)
    df = pd.concat(dfs, ignore_index=True)
    print(f"  Total rows: {len(df)}")
    return df


def date_split(df: pd.DataFrame, n_valid: int = 2, n_test: int = 2):
    """Temporal date-based split (no shuffle). Fixed n_valid and n_test days."""
    dates = sorted(df['trade_date'].unique())
    n = len(dates)
    assert n > n_valid + n_test, f"Not enough dates ({n}) for valid={n_valid} + test={n_test}"
    train_dates = dates[:n - n_valid - n_test]
    valid_dates = dates[n - n_valid - n_test:n - n_test]
    test_dates  = dates[n - n_test:]
    return (
        df[df['trade_date'].isin(train_dates)],
        df[df['trade_date'].isin(valid_dates)],
        df[df['trade_date'].isin(test_dates)],
    )


def load_datasets_split(pattern: str, n_valid: int = 2, n_test: int = 2):
    """Memory-efficient load + split: yields (df, split_type) per file."""
    import gc
    files = sorted(glob.glob(pattern))
    if not files:
        raise FileNotFoundError(f"No parquet files found matching: {pattern}")

    # First pass: determine date split
    all_dates = set()
    for f in files:
        df_tmp = pd.read_parquet(f, columns=['trade_date'])
        all_dates.update(df_tmp['trade_date'].unique())
        del df_tmp
        gc.collect()

    dates = sorted(all_dates)
    n = len(dates)
    assert n > n_valid + n_test, f"Not enough dates ({n}) for valid={n_valid} + test={n_test}"

    train_dates = set(dates[:n - n_valid - n_test])
    valid_dates = set(dates[n - n_valid - n_test:n - n_test])
    test_dates  = set(dates[n - n_test:])

    print(f"[TrainDrift] Loading {len(files)} dataset file(s) with temporal split...")
    print(f"  Dates: {len(train_dates)} train, {len(valid_dates)} valid, {len(test_dates)} test")

    # Second pass: yield files one at a time with split label
    for f in files:
        df = pd.read_parquet(f)
        date = df['trade_date'].iloc[0]
        if date in train_dates:
            split = 'train'
        elif date in valid_dates:
            split = 'valid'
        else:
            split = 'test'
        yield df, split, date


def get_feature_cols(df: pd.DataFrame) -> list[str]:
    return [c for c in df.columns if c not in _DROP_COLS]


def train_drift_model(dataset_glob: str, output_path: str,
                      n_valid: int = 2, n_test: int = 2) -> None:
    import xgboost as xgb
    from sklearn.metrics import mean_absolute_error
    import joblib

    # First pass: determine date split and collect file info
    files = sorted(glob.glob(dataset_glob))
    all_dates = set()
    for f in files:
        df_tmp = pd.read_parquet(f, columns=['trade_date'])
        all_dates.update(df_tmp['trade_date'].unique())
        del df_tmp

    dates = sorted(all_dates)
    n = len(dates)
    assert n > n_valid + n_test, f"Not enough dates ({n}) for valid={n_valid} + test={n_test}"
    train_dates = set(dates[:n - n_valid - n_test])
    valid_dates = set(dates[n - n_valid - n_test:n - n_test])
    test_dates  = set(dates[n - n_test:])

    print(f"[TrainDrift] Processing {len(files)} dataset file(s) with temporal split...")
    print(f"  Train: {sorted(train_dates)[0]}..{sorted(train_dates)[-1]} ({len(train_dates)}d)")
    print(f"  Valid: {sorted(valid_dates)} ({len(valid_dates)}d)")
    print(f"  Test:  {sorted(test_dates)} ({len(test_dates)}d)")

    # Load validation and test sets with subsampling
    print("[TrainDrift] Loading validation and test sets...")
    MAX_VALID_ROWS = 500_000
    MAX_TEST_ROWS = 500_000

    valid_parts, test_parts = [], []
    valid_rows, test_rows = 0, 0

    for f in files:
        date = pd.read_parquet(f, columns=['trade_date'])['trade_date'].iloc[0]
        if date in valid_dates and valid_rows < MAX_VALID_ROWS:
            df = pd.read_parquet(f)
            remaining = MAX_VALID_ROWS - valid_rows
            if len(df) <= remaining:
                valid_parts.append(df)
                valid_rows += len(df)
            else:
                valid_parts.append(df.sample(n=remaining, random_state=42))
                valid_rows = MAX_VALID_ROWS
        elif date in test_dates and test_rows < MAX_TEST_ROWS:
            df = pd.read_parquet(f)
            remaining = MAX_TEST_ROWS - test_rows
            if len(df) <= remaining:
                test_parts.append(df)
                test_rows += len(df)
            else:
                test_parts.append(df.sample(n=remaining, random_state=42))
                test_rows = MAX_TEST_ROWS

    valid_df = pd.concat(valid_parts, ignore_index=True) if valid_parts else pd.DataFrame()
    test_df = pd.concat(test_parts, ignore_index=True) if test_parts else pd.DataFrame()
    del valid_parts, test_parts
    import gc; gc.collect()

    # For training set: use iterative concatenation with smaller chunks
    # Target: ~2M rows for training (to fit in memory)
    MAX_TRAIN_ROWS = 2_000_000
    CHUNK_ROWS = 500_000  # Process in chunks

    print(f"[TrainDrift] Loading training set (subsample to ~{MAX_TRAIN_ROWS:,} rows)...")
    train_df = None
    train_rows_collected = 0

    for f in files:
        if train_rows_collected >= MAX_TRAIN_ROWS:
            break

        date = pd.read_parquet(f, columns=['trade_date'])['trade_date'].iloc[0]
        if date not in train_dates:
            continue

        df = pd.read_parquet(f)
        df = df.dropna(subset=[_LABEL])

        if train_df is None:
            n_take = min(MAX_TRAIN_ROWS, len(df))
            train_df = df.sample(n=n_take, random_state=42) if n_take < len(df) else df
            train_rows_collected = len(train_df)
        else:
            remaining = MAX_TRAIN_ROWS - train_rows_collected
            if remaining > 0:
                to_add = min(remaining, len(df))
                df_chunk = df.sample(n=to_add, random_state=42) if to_add < len(df) else df
                train_df = pd.concat([train_df, df_chunk], ignore_index=True)
                train_rows_collected = len(train_df)
                del df_chunk
                gc.collect()

        del df
        gc.collect()

    feature_cols = get_feature_cols(train_df)
    print(f"  Feature columns ({len(feature_cols)}): {feature_cols[:10]}...")
    print(f"  Split: train={len(train_df)}, valid={len(valid_df)}, test={len(test_df)}")

    # Build DMatrices — fall back to training set when valid/test are empty
    print("[TrainDrift] Creating DMatrices...")
    dtrain = xgb.DMatrix(train_df[feature_cols], label=train_df[_LABEL])
    _eval_df   = valid_df if len(valid_df) > 0 else train_df
    _test_df   = test_df  if len(test_df)  > 0 else _eval_df
    dvalid = xgb.DMatrix(_eval_df[feature_cols], label=_eval_df[_LABEL])
    dtest  = xgb.DMatrix(_test_df[feature_cols], label=_test_df[_LABEL])

    del train_df, valid_df, test_df
    gc.collect()

    print("[TrainDrift] Training XGBRegressor (signed_drift_10s_bp)...")
    params = {
        'max_depth': 5,
        'learning_rate': 0.05,
        'subsample': 0.8,
        'colsample_bytree': 0.8,
        'random_state': 42,
    }

    reg = xgb.train(
        params,
        dtrain,
        num_boost_round=300,
        evals=[(dvalid, 'validation')],
        verbose_eval=50,
    )

    # Predict on test set
    preds_test = reg.predict(dtest)
    y_test = dtest.get_label()

    mae = mean_absolute_error(y_test, preds_test)
    # sign_acc_all is biased: 66%+ of labels are exactly 0, and a regressor never
    # predicts exactly 0, so it will always "fail" those. Report both.
    sign_acc_all = np.mean(np.sign(preds_test) == np.sign(y_test))
    nonzero_mask = y_test != 0
    sign_acc_nonzero = (
        float(np.mean(np.sign(preds_test[nonzero_mask]) == np.sign(y_test[nonzero_mask])))
        if nonzero_mask.any() else float('nan')
    )

    # Top-bottom-quartile spread
    q75 = np.percentile(y_test, 75)
    q25 = np.percentile(y_test, 25)
    top_mask = y_test >= q75
    bot_mask = y_test <= q25
    top_mean_pred = float(preds_test[top_mask].mean()) if top_mask.any() else float('nan')
    bot_mean_pred = float(preds_test[bot_mask].mean()) if bot_mask.any() else float('nan')
    tb_spread = top_mean_pred - bot_mean_pred

    print(f"  [Test] Regressor — MAE={mae:.4f}  "
          f"SignAcc(all)={sign_acc_all:.4f}  SignAcc(nonzero)={sign_acc_nonzero:.4f}  "
          f"TopBotSpread={tb_spread:.4f}")

    # Save model
    os.makedirs(os.path.dirname(output_path) or '.', exist_ok=True)
    model_dict = {
        'regressor':       reg,
        'feature_columns': feature_cols,
        'version':         'v1.1',
        'trained_date':    datetime.today().strftime('%Y-%m-%d'),
    }
    joblib.dump(model_dict, output_path)
    print(f"[TrainDrift] Model saved to {output_path}")


def main():
    parser = argparse.ArgumentParser(description='Train drift model')
    parser.add_argument('--dataset-glob', default='training/datasets/drift_dataset_*.parquet')
    parser.add_argument('--output',       default='models/drift_model_v1.1.pkl')
    parser.add_argument('--n-valid',      type=int, default=2)
    parser.add_argument('--n-test',       type=int, default=2)
    args = parser.parse_args()

    glob_path   = args.dataset_glob
    output_path = args.output
    if not os.path.isabs(glob_path):
        glob_path = os.path.join(_BASE, glob_path)
    if not os.path.isabs(output_path):
        output_path = os.path.join(_BASE, output_path)

    train_drift_model(glob_path, output_path, n_valid=args.n_valid, n_test=args.n_test)


if __name__ == '__main__':
    main()
