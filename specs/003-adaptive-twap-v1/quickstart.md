# Quickstart: Adaptive TWAP v1 (Pulse)

**Branch**: `003-adaptive-twap-v1` | **Date**: 2026-03-24

---

## Prerequisites

```bash
# 1. Activate venv
D:/GTHT/optimal_execution/.venv/Scripts/activate

# 2. Install new dependencies (one-time)
pip install xgboost joblib

# 3. Verify HDB access
python -c "from hft_py.strategy_api import strategy_run; print('hft_py ok')"
```

---

## Step 1 — Construct Training Datasets

```bash
# Fill dataset: one row per real child order submission
python training/build_fill_dataset.py --date 20251219

# Drift dataset: one row per 3-second decision point in parent order windows
python training/build_drift_dataset.py --date 20251219

# Multi-date (if more data available):
# python training/build_fill_dataset.py --date 20251220
# python training/build_drift_dataset.py --date 20251220
```

Output: `training/datasets/fill_dataset_20251219.parquet`, `drift_dataset_20251219.parquet`

---

## Step 2 — Train Models

```bash
# Train Fill model (classifier + regressor)
python training/train_fill_model.py \
    --dataset-glob "training/datasets/fill_dataset_*.parquet" \
    --output models/fill_model_v1.1.pkl

# Train Drift model (regressor)
python training/train_drift_model.py \
    --dataset-glob "training/datasets/drift_dataset_*.parquet" \
    --output models/drift_model_v1.1.pkl
```

Output includes evaluation metrics printed to stdout and model files saved.

---

## Step 3 — Enable Adaptive Mode

Edit `config/strategy.yaml`:

```yaml
version: v1.1          # ← bump version for new results dir

adaptive:
  enabled: true
  fill_model_path: models/fill_model_v1.1.pkl
  drift_model_path: models/drift_model_v1.1.pkl
  # ... other params at defaults
```

---

## Step 4 — Run Backtest (Adaptive)

```bash
# Check monitor (optional)
curl -s http://localhost:8765/health

# If monitor running:
set MONITOR_SERVER_URL=http://localhost:8765
python run_backtest.py --workers 4

# Without monitor:
python run_backtest.py --workers 4
```

Results: `results/v1.1/`

---

## Step 5 — Evaluate

```bash
python eval.py
```

Compare `results/v1.1/` vs `results/v1.0/` for TWAP saving, completion rate, child order count.

---

## Step 6 — Inspect Decision Logs

```python
import pandas as pd, json

records = [json.loads(l) for l in open("results/v1.1/decision_log_20251219.jsonl")]
df = pd.json_normalize(records, "candidates", meta=["ts", "symbol", "chosen_action"])
print(df.groupby("action")["total_score"].mean().sort_values(ascending=False))
```

---

## Baseline Comparison (revert to v1.0 behaviour)

```yaml
# config/strategy.yaml
version: v1.0
adaptive:
  enabled: false
```

```bash
python run_backtest.py --workers 4
# Results go to results/v1.0/ — original baseline unchanged
```

---

## Troubleshooting

| Symptom | Cause | Fix |
|---------|-------|-----|
| `WARNING: FillModel not loaded, using fallback` | Model file missing | Run Step 2 or set `adaptive.enabled: false` |
| `state is None` in logs | Tick data stale / unavailable | Normal at market open; strategy falls back to mid-price |
| `child_qty = 0 after round_lot` | Shortfall too small | No order issued, normal behaviour |
| Decision log missing | `decision_log_enabled: false` | Set to `true` in config |
