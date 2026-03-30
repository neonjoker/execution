# Quickstart: Adaptive TWAP v1.3 (Repair)

**Branch**: `005-adaptive-twap-v13`

## Prerequisites

```bash
D:/GTHT/optimal_execution/.venv/Scripts/activate
```

## Memory Safety

- All v1.3 offline scripts should be run with bounded-memory settings first.
- Prefer small `--symbol-batch-size`, single-date runs, and incremental parquet outputs over multi-date all-at-once runs.
- For institution distillation smoke runs, start with `--workers 1 --symbol-batch-size 2 --max-parents 50`.

## 1. Preserve Safety and Extend Logging First

Implement the v1.3 runtime scaffolding before retraining models:

- `strategy/execution_mode.py`
- `strategy/reprice_trigger.py`
- `strategy/cross_trigger.py`
- extended `strategy/action_scorer.py`
- extended `twap_strategy.py`
- hardened `training/validate_decision_log.py`

Smoke test:

```bash
python twap_strategy.py --date 20251219
python training/validate_decision_log.py --date 20251219 --results-dir results/v1.3
```

Pass criteria:

- zero safety violations
- decision rows contain mode/trigger fields
- no malformed decision-log lines

## 2. Build v1.3 Datasets

Run after state and feature pipeline changes are in place.

```bash
python training/build_new_order_fill_v2.py --dates 20251219 --workers 4
python training/build_resting_keep_dataset.py --dates 20251219 --workers 4
python training/build_toxicity_dataset_v2.py --dates 20251219 --workers 4
python training/build_institution_action_dataset.py --dates 20251219 --workers 1 --symbol-batch-size 2 --max-parents 50
python training/analyze_incomplete_orders.py --dates 20251219 --results-dir results/v1.2
```

Pass criteria:

- non-empty outputs
- expected v1.3 columns present
- no future leakage in label generation

## 3. Train / Refresh Models

```bash
python training/train_fill_model.py --dataset-glob "training/datasets/*fill*v1.3*.parquet"
python training/train_resting_keep_model.py --dataset-glob "training/datasets/*resting*v1.3*.parquet"
python training/train_toxicity_model.py --dataset-glob "training/datasets/*toxicity*v1.3*.parquet"
python training/train_institution_policy_model.py --dataset-glob "training/datasets/*institution*.parquet"
```

Expected outputs:

- `models/fill_model_v1.3.pkl`
- `models/resting_keep_model_v1.3.pkl`
- `models/toxicity_model_v1.3.pkl`
- `models/institution_policy_prior_v1.3.pkl`

## 4. Enable v1.3 in Config

Update [strategy.yaml](D:/GTHT/execution/config/strategy.yaml) with:

- `version: v1.3`
- v1.3 model artifact paths
- repair thresholds
- trigger thresholds
- institution prior weights

## 5. Run Full Backtest

Check monitor first:

```bash
curl -s http://localhost:8765/health
```

If monitor is available:

```bash
set MONITOR_SERVER_URL=http://localhost:8765
python run_backtest.py --workers 4
```

If not:

```bash
python run_backtest.py --workers 4
```

## 6. Validate v1.3 Gates

```bash
python training/validate_decision_log.py --date 20251219 --results-dir results/v1.3
python eval.py --dates 20251219 --tca
python training/analyze_stale_orders.py --date 20251219 --results-dir results/v1.3
python training/analyze_trigger_activation.py --date 20251219 --results-dir results/v1.3
python training/analyze_institution_prior_alignment.py --date 20251219 --results-dir results/v1.3
```

## Acceptance Checklist

- [ ] Safety: no overfill, no negative ledger fields, no malformed decision-log lines
- [ ] Activation: `CANCEL_AND_REPRICE_PASSIVE` and `CANCEL_AND_CROSS` activate in stale/high-pressure slices
- [ ] Completion: v1.3 beats v1.2 on full completion and incomplete shortfall
- [ ] Price preservation: v1.3 keeps timing alpha on fully completed shared orders
- [ ] Priors/analysis: institution priors populate logs and all analysis scripts produce non-empty outputs
