"""
Train institution action prior + size prior model.
"""

from __future__ import annotations

import argparse
import glob
import os
import sys

import pandas as pd
import numpy as np

_BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _BASE)

_DROP_COLS = {
    'trade_date', 'symbol', 'institution_parent_id', 'decision_ts', 'dataset_version',
    'sample_type', 'action_label', 'inst_child_qty', 'inst_child_qty_ratio_remaining',
    'inst_child_qty_ratio_depth1', 'inst_child_qty_ratio_trade10s',
}

_ACTION_ORDER = [
    'WAIT',
    'PLACE_PASSIVE_BEST',
    'PLACE_PASSIVE_IMPROVE',
    'PLACE_AGGRESSIVE_CROSS',
    'KEEP_EXISTING',
    'CANCEL_EXISTING',
    'CANCEL_AND_REPRICE_PASSIVE',
    'CANCEL_AND_CROSS',
]


def main() -> None:
    parser = argparse.ArgumentParser(description='Train institution policy prior model')
    parser.add_argument('--dataset-glob', required=True)
    parser.add_argument('--output', default='models/institution_policy_prior_v1.3.pkl')
    parser.add_argument('--sample-frac', type=float, default=0.25)
    args = parser.parse_args()

    from xgboost import XGBClassifier, XGBRegressor
    import joblib

    pattern = args.dataset_glob if os.path.isabs(args.dataset_glob) else os.path.join(_BASE, args.dataset_glob)
    files = sorted(glob.glob(pattern))
    if not files:
        raise FileNotFoundError(f'No files found: {pattern}')

    dfs = []
    skipped_files: list[tuple[str, str]] = []
    for path in files:
        try:
            df = pd.read_parquet(path)
        except Exception as exc:
            skipped_files.append((path, str(exc)))
            print(f'[InstitutionPrior][WARN] Skip unreadable dataset: {path} ({exc})')
            continue
        if args.sample_frac < 1.0:
            df = df.sample(frac=args.sample_frac, random_state=42)
        dfs.append(df)
    if skipped_files:
        print(f'[InstitutionPrior][WARN] skipped_files={len(skipped_files)}')
    if not dfs:
        raise RuntimeError(f'No readable institution dataset files found for pattern: {pattern}')
    df = pd.concat(dfs, ignore_index=True)
    df = df[df['action_label'].isin(_ACTION_ORDER)].copy()
    df = df.sort_values(['trade_date', 'decision_ts']).reset_index(drop=True)
    if df.empty:
        raise RuntimeError('Institution dataset is empty after filtering')

    feature_cols = [
        c for c in df.columns
        if c not in _DROP_COLS and pd.api.types.is_numeric_dtype(df[c])
    ]
    X = df[feature_cols].fillna(0.0)
    present_actions = [name for name in _ACTION_ORDER if name in set(df['action_label'])]
    label_to_idx = {name: i for i, name in enumerate(present_actions)}
    y_action = df['action_label'].map(label_to_idx).astype(int)
    y_size = df['inst_child_qty_ratio_remaining'].fillna(0.0).clip(0.0, 2.0)

    n = len(df)
    train_end = int(n * 0.7)
    valid_end = int(n * 0.85)

    X_train = X.iloc[:train_end]
    X_valid = X.iloc[train_end:valid_end] if valid_end > train_end else X.iloc[:train_end]
    y_action_train = y_action.iloc[:train_end]
    y_action_valid = y_action.iloc[train_end:valid_end] if valid_end > train_end else y_action.iloc[:train_end]
    y_size_train = y_size.iloc[:train_end]
    y_size_valid = y_size.iloc[train_end:valid_end] if valid_end > train_end else y_size.iloc[:train_end]

    action_model = XGBClassifier(
        n_estimators=250,
        max_depth=5,
        learning_rate=0.05,
        subsample=0.8,
        colsample_bytree=0.8,
        objective='multi:softprob',
        num_class=len(present_actions),
        eval_metric='mlogloss',
        random_state=42,
    )
    action_model.fit(X_train, y_action_train, eval_set=[(X_valid, y_action_valid)], verbose=False)

    size_model = XGBRegressor(
        n_estimators=250,
        max_depth=5,
        learning_rate=0.05,
        subsample=0.8,
        colsample_bytree=0.8,
        random_state=42,
    )
    size_model.fit(X_train, y_size_train, eval_set=[(X_valid, y_size_valid)], verbose=False)

    if len(y_action_valid):
        action_pred = action_model.predict(X_valid)
        action_pred = np.asarray(action_pred)
        if action_pred.ndim == 2:
            top1 = action_pred.argmax(axis=1)
        else:
            top1 = action_pred.reshape(-1)
        top1_acc = float((top1 == y_action_valid.to_numpy()).mean())
    else:
        top1_acc = 0.0
    size_mae = float(np.abs(size_model.predict(X_valid) - y_size_valid.to_numpy()).mean()) if len(y_size_valid) else 0.0
    print(f'[InstitutionPrior] validation top1={top1_acc:.4f} size_mae={size_mae:.4f}')

    output = args.output if os.path.isabs(args.output) else os.path.join(_BASE, args.output)
    os.makedirs(os.path.dirname(output), exist_ok=True)
    joblib.dump(
        {
            'action_model': action_model,
            'size_model': size_model,
            'feature_columns': feature_cols,
            'action_labels': present_actions,
            'version': 'v1.3',
            'trained_date': pd.Timestamp.now().strftime('%Y-%m-%d'),
            'validation_top1': top1_acc,
            'validation_size_mae': size_mae,
        },
        output,
    )
    print(f'[InstitutionPrior] Model saved to {output}')


if __name__ == '__main__':
    main()
