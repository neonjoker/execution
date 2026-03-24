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
               'fill_qty_5s', 'fill_prob_5s', 'fill_ratio_5s', 'is_aggressive',
               'decision_time', 'action_type'}


def _encode_categoricals(df: pd.DataFrame) -> pd.DataFrame:
    if 'action_type' in df.columns:
        action_map = {'PASSIVE_BEST': 0, 'PASSIVE_IMPROVE': 1,
                      'AGGRESSIVE_CROSS': 2, 'AGGRESSIVE_PLUS': 3}
        df = df.copy()
        df['action_type'] = df['action_type'].map(action_map).fillna(0).astype(int)
    return df


def load_datasets(pattern: str) -> pd.DataFrame:
    files = sorted(glob.glob(pattern))
    if not files:
        raise FileNotFoundError(f"No parquet files found matching: {pattern}")
    print(f"[TrainFill] Loading {len(files)} dataset file(s)...")
    dfs = [pd.read_parquet(f) for f in files]
    df  = pd.concat(dfs, ignore_index=True)
    print(f"  Total rows: {len(df)}")
    return df


def date_split(df: pd.DataFrame, train_frac=0.70, valid_frac=0.15):
    """Temporal date-based split (no shuffle)."""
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


def train_fill_model(dataset_glob: str, output_path: str) -> None:
    from xgboost import XGBClassifier, XGBRegressor
    from sklearn.metrics import roc_auc_score, log_loss, mean_absolute_error, mean_squared_error
    import joblib

    df = load_datasets(dataset_glob)
    df = _encode_categoricals(df)
    df = df.dropna(subset=[_LABEL_CLF, _LABEL_REG])

    train_df, valid_df, test_df = date_split(df)
    print(f"  Split: train={len(train_df)}, valid={len(valid_df)}, test={len(test_df)}")

    feature_cols = get_feature_cols(df)
    print(f"  Feature columns ({len(feature_cols)}): {feature_cols[:10]}...")

    X_train, y_clf_train, y_reg_train = (
        train_df[feature_cols], train_df[_LABEL_CLF], train_df[_LABEL_REG]
    )
    X_valid, y_clf_valid, y_reg_valid = (
        valid_df[feature_cols], valid_df[_LABEL_CLF], valid_df[_LABEL_REG]
    )
    X_test, y_clf_test, y_reg_test = (
        test_df[feature_cols], test_df[_LABEL_CLF], test_df[_LABEL_REG]
    )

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
                print("  [OK] AGGRESSIVE expected fill > PASSIVE_BEST ✓")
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
    args = parser.parse_args()

    glob_path   = args.dataset_glob
    output_path = args.output
    if not os.path.isabs(glob_path):
        glob_path = os.path.join(_BASE, glob_path)
    if not os.path.isabs(output_path):
        output_path = os.path.join(_BASE, output_path)

    train_fill_model(glob_path, output_path)


if __name__ == '__main__':
    main()
