"""
Train Fill model (classifier + regressor) from fill datasets.

Usage:
    python training/train_fill_model.py \
        --dataset-glob "training/datasets/fill_dataset_*.parquet" \
        --output models/fill_model_v1.1.pkl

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


_LABEL_CLF = 'fill_prob_5s'
_LABEL_REG = 'fill_ratio_5s'
_DROP_COLS  = {'trade_date', 'symbol', 'parent_order_id', 'child_order_id',
               'fill_qty_5s', 'fill_prob_5s', 'fill_ratio_5s',
               'fill_qty_10s', 'marketable_fill_proxy_1s', 'marketable_fill_proxy_3s',
               'is_aggressive', 'decision_time', 'action_type'}


def _encode_categoricals(df: pd.DataFrame) -> pd.DataFrame:
    if 'action_type' in df.columns:
        action_map = {'PASSIVE_BEST': 0, 'PASSIVE_IMPROVE': 1,
                      'AGGRESSIVE_CROSS': 2, 'AGGRESSIVE_PLUS': 3}
        df = df.copy()
        df['action_type'] = df['action_type'].map(action_map).fillna(0).astype(int)
    return df


def _coerce_model_features(df: pd.DataFrame, feature_cols: list[str]) -> tuple[pd.DataFrame, list[str]]:
    """Keep only numeric/bool features so XGBoost and runtime inference stay aligned."""
    keep_cols: list[str] = []
    dropped: list[str] = []
    for col in feature_cols:
        dtype = df[col].dtype
        if pd.api.types.is_bool_dtype(dtype) or pd.api.types.is_numeric_dtype(dtype):
            keep_cols.append(col)
        else:
            dropped.append(f"{col}:{dtype}")
    if dropped:
        preview = ', '.join(dropped[:10])
        suffix = '...' if len(dropped) > 10 else ''
        print(f"  Dropping non-numeric feature columns ({len(dropped)}): {preview}{suffix}")
    coerced = df[keep_cols].copy()
    for col in keep_cols:
        if pd.api.types.is_bool_dtype(coerced[col].dtype):
            coerced[col] = coerced[col].astype(np.int8)
    coerced = coerced.fillna(0.0)
    return coerced, keep_cols


def load_datasets(pattern: str) -> pd.DataFrame:
    files = sorted(glob.glob(pattern))
    if not files:
        raise FileNotFoundError(f"No parquet files found matching: {pattern}")
    print(f"[TrainFill] Loading {len(files)} dataset file(s)...")
    dfs = [pd.read_parquet(f) for f in files]
    df  = pd.concat(dfs, ignore_index=True)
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

    def _range(lst): return f"{lst[0]}..{lst[-1]}" if lst else "(none)"
    print(f"  Date split: train={_range(train_dates)} ({len(train_dates)}d)"
          f"  valid={_range(valid_dates)} ({len(valid_dates)}d)"
          f"  test={_range(test_dates)} ({len(test_dates)}d)")

    return (
        df[df['trade_date'].isin(train_dates)],
        df[df['trade_date'].isin(valid_dates)],
        df[df['trade_date'].isin(test_dates)],
    )


def get_feature_cols(df: pd.DataFrame) -> list[str]:
    return [c for c in df.columns if c not in _DROP_COLS]


def train_fill_model(dataset_glob: str, output_path: str,
                     n_valid: int = 2, n_test: int = 2) -> None:
    from xgboost import XGBClassifier, XGBRegressor
    from sklearn.metrics import roc_auc_score, log_loss, mean_absolute_error, mean_squared_error
    import joblib

    df = load_datasets(dataset_glob)
    df = _encode_categoricals(df)
    df = df.dropna(subset=[_LABEL_CLF, _LABEL_REG])

    train_df, valid_df, test_df = date_split(df, n_valid=n_valid, n_test=n_test)
    print(f"  Split: train={len(train_df)}, valid={len(valid_df)}, test={len(test_df)}")

    feature_cols = get_feature_cols(df)
    print(f"  Feature columns ({len(feature_cols)}): {feature_cols[:10]}...")

    X_all, feature_cols = _coerce_model_features(df, feature_cols)
    X_train = X_all.loc[train_df.index]
    y_clf_train = train_df[_LABEL_CLF]
    y_reg_train = train_df[_LABEL_REG]
    X_valid  = X_all.loc[valid_df.index] if len(valid_df) else X_train
    y_clf_valid = valid_df[_LABEL_CLF] if len(valid_df)  else train_df[_LABEL_CLF]
    y_reg_valid = valid_df[_LABEL_REG] if len(valid_df)  else train_df[_LABEL_REG]
    X_test  = X_all.loc[test_df.index] if len(test_df) else X_valid
    y_clf_test = test_df[_LABEL_CLF]   if len(test_df)   else y_clf_valid
    y_reg_test = test_df[_LABEL_REG]   if len(test_df)   else y_reg_valid

    # ── Classifier ───────────────────────────────────────────────────────────
    print("[TrainFill] Training XGBClassifier (fill_prob_5s)...")
    clf = XGBClassifier(
        n_estimators=300, max_depth=5, learning_rate=0.05,
        subsample=0.8, colsample_bytree=0.8,
        use_label_encoder=False, eval_metric='logloss',
        random_state=42,
    )
    clf.fit(X_train, y_clf_train,
            eval_set=[(X_valid, y_clf_valid)],
            verbose=50)

    clf_proba_test = clf.predict_proba(X_test)[:, 1]
    auc  = roc_auc_score(y_clf_test, clf_proba_test)
    lloss = log_loss(y_clf_test, clf_proba_test)
    print(f"  [Test] Classifier — AUC={auc:.4f}  LogLoss={lloss:.4f}")

    # ── Regressor ────────────────────────────────────────────────────────────
    print("[TrainFill] Training XGBRegressor (fill_ratio_5s)...")
    reg = XGBRegressor(
        n_estimators=300, max_depth=5, learning_rate=0.05,
        subsample=0.8, colsample_bytree=0.8,
        random_state=42,
    )
    reg.fit(X_train, y_reg_train,
            eval_set=[(X_valid, y_reg_valid)],
            verbose=50)

    reg_preds_test = reg.predict(X_test).clip(0, 1)
    mae  = mean_absolute_error(y_reg_test, reg_preds_test)
    rmse = np.sqrt(mean_squared_error(y_reg_test, reg_preds_test))
    print(f"  [Test] Regressor  — MAE={mae:.4f}  RMSE={rmse:.4f}")

    # ── Bucket ordering check ─────────────────────────────────────────────
    if 'action_type' in test_df.columns:
        test_df = test_df.copy()
        test_df['clf_pred']  = clf_proba_test
        test_df['reg_pred']  = reg_preds_test
        test_df['efq_pred']  = test_df['clf_pred'] * test_df['reg_pred'] * test_df['order_qty']
        by_action = test_df.groupby('action_type')['efq_pred'].mean()
        print(f"  [Test] Expected fill qty by action_type:\n{by_action}")
        if 2 in by_action and 0 in by_action:  # AGGRESSIVE(2) vs PASSIVE_BEST(0)
            if by_action[2] > by_action[0]:
                print("  [OK] AGGRESSIVE expected fill > PASSIVE_BEST")
            else:
                print("  [WARN] Bucket ordering check failed — model may need more data")

    # ── Save ─────────────────────────────────────────────────────────────────
    os.makedirs(os.path.dirname(output_path) or '.', exist_ok=True)
    model_dict = {
        'classifier':      clf,
        'regressor':       reg,
        'feature_columns': feature_cols,
        'version':         'v1.1',
        'trained_date':    datetime.today().strftime('%Y-%m-%d'),
    }
    joblib.dump(model_dict, output_path)
    print(f"[TrainFill] Model saved to {output_path}")


def main():
    parser = argparse.ArgumentParser(description='Train fill model')
    parser.add_argument('--dataset-glob', default='training/datasets/fill_dataset_*.parquet')
    parser.add_argument('--output',       default='models/fill_model_v1.1.pkl')
    parser.add_argument('--n-valid',      type=int, default=2)
    parser.add_argument('--n-test',       type=int, default=2)
    args = parser.parse_args()

    glob_path   = args.dataset_glob
    output_path = args.output
    if not os.path.isabs(glob_path):
        glob_path = os.path.join(_BASE, glob_path)
    if not os.path.isabs(output_path):
        output_path = os.path.join(_BASE, output_path)

    train_fill_model(glob_path, output_path, n_valid=args.n_valid, n_test=args.n_test)


if __name__ == '__main__':
    main()
