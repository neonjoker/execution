# Quickstart: Adaptive TWAP v1.2 (Ledger)

**Branch**: `004-adaptive-twap-v12`

## Prerequisites

```bash
# Activate venv (always required)
D:/GTHT/optimal_execution/.venv/Scripts/activate
```

## Phase 1: Safety Gate — Run First, No Model Changes

```bash
# After implementing InventoryLedger + OrderStateMachine + SafetyChecks
# and integrating into twap_strategy.py:

# Single-date smoke test
python twap_strategy.py --date 20251219

# Multi-date safety validation
python run_backtest.py --workers 4

# Check safety invariants in decision log
python training/validate_decision_log.py --date 20251219 --results-dir results/v1.2

# Evaluate completion rates
python eval.py
```

**Pass criteria**: 0 overfill events, 0 negative ledger fields in log.

## Phase 4: Build Datasets

```bash
# Build all three datasets (run after Phase 2/3 state builder is ready)

python training/build_new_order_fill_v2.py \
  --dates 20251215,20251216,20251217,20251218,20251219 \
  --workers 4

python training/build_resting_keep_dataset.py \
  --dates 20251215,20251216,20251217,20251218,20251219 \
  --workers 4

python training/build_toxicity_dataset_v2.py \
  --dates 20251215,20251216,20251217,20251218,20251219 \
  --workers 4
```

## Phase 5: Train Models

```bash
python training/train_fill_model.py \
  --dataset-glob "training/datasets/new_order_fill_v2_*.parquet" \
  --output models/fill_model_v1.2.pkl

python training/train_resting_keep_model.py \
  --dataset-glob "training/datasets/resting_keep_*.parquet" \
  --output models/resting_keep_model_v1.2.pkl

python training/train_toxicity_model.py \
  --dataset-glob "training/datasets/toxicity_v2_*.parquet" \
  --output models/toxicity_model_v1.2.pkl
```

## Phase 6: Full Backtest

```bash
# Check if monitor is running
curl -s http://localhost:8765/health

# Run with monitoring (if available)
set MONITOR_SERVER_URL=http://localhost:8765
python run_backtest.py --workers 4

# Evaluate all tiers
python training/validate_decision_log.py --date 20251219 --results-dir results/v1.2
python eval.py
```

## Config: Enable v1.2

Edit `config/strategy.yaml`:
```yaml
version: v1.2
adaptive:
  enabled: true
  fill_model_path: models/fill_model_v1.2.pkl
  resting_keep_model_path: models/resting_keep_model_v1.2.pkl
  toxicity_model_path: models/toxicity_model_v1.2.pkl
```

## Acceptance Tier Checklist

- [ ] **Tier 1 Safety**: `validate_decision_log.py` reports 0 violations; `eval.py` shows 0 overfill
- [ ] **Tier 2 Behaviour**: Decision log shows non-zero KEEP/CANCEL/REPRICE; action distribution < 90% on any single type
- [ ] **Tier 3 Models**: Fill AUC ≥ 0.81; RestingKeep model stratifies; Toxicity model discriminates
- [ ] **Tier 4 Quality**: TWAP saving ≥ v1.1; cancel ratio ≤ 3× v1.1; child order count ≤ 150% of v1.1

## Key Files

| File | Purpose |
|------|---------|
| `execution/inventory_ledger.py` | Quantity accounting — the safety core |
| `execution/order_state_machine.py` | Child order state tracking |
| `execution/safety_checks.py` | Pre-action and pre-submission filters |
| `features/state_builder.py` | Extended state dict with event-stream and resting-order fields |
| `strategy/action_generator.py` | Unified action space: WAIT/KEEP/CANCEL/PLACE |
| `strategy/action_scorer.py` | Unified scoring with all three models |
| `models/resting_keep_model.py` | Resting order keep-value prediction |
| `models/toxicity_model.py` | Short-term toxicity / adverse selection prediction |
| `training/validate_decision_log.py` | Safety invariant validation script |
