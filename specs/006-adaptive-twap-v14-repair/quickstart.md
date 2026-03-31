# Quickstart: Adaptive TWAP v1.4 — Repair Loop Closure

**Branch**: `006-adaptive-twap-v14-repair` | **Date**: 2026-03-30

---

## Prerequisites

1. Virtual environment activated: `D:/GTHT/optimal_execution/.venv/Scripts/activate`
2. v1.3 model files present in `models/`:
   - `fill_model_v1.3.pkl`
   - `resting_keep_model_v1.3.pkl`
   - `toxicity_model_v1.3.pkl`
   - `institution_policy_prior_v1.3.pkl`
3. Parent orders generated for evaluation dates
4. `config/strategy.yaml` updated with `version: v1.4` and v1.4 weight values

---

## 1. Verify Config

Confirm `config/strategy.yaml` has v1.4 settings:

```bash
grep -E "version:|institution_prior_repair|repair_keep_penalty|repair_cross_bonus|cross_trigger_bonus|reprice_trigger_bonus" config/strategy.yaml
```

Expected:
```
version: v1.4
institution_prior_repair_weight: 0.05
institution_size_prior_repair_weight: 0.03
institution_top_action_repair_bonus: 0.01
repair_keep_penalty: 0.15
repair_cross_bonus: 0.20
repair_passive_bonus: 0.12
reprice_trigger_bonus: 0.15
cross_trigger_bonus: 0.20
```

---

## 2. Single-Date Smoke Test

```bash
# Check monitor service
curl -s http://localhost:8765/health

# Run single date
set MONITOR_SERVER_URL=http://localhost:8765
python twap_strategy.py --date 20251219
```

---

## 3. Validate Decision Log

```bash
python training/validate_decision_log.py --date 20251219 --results-dir results/v1.4
```

Check for:
- Zero safety violations
- `pending_reprice_lifecycle_complete` check passes
- `recent_fill_qty_10s` appears with non-zero values
- `pressure_score_components` present in repair-mode rows
- `institution_prior_bonus` non-zero in repair-mode rows

---

## 4. Multi-Date Backtest

```bash
set MONITOR_SERVER_URL=http://localhost:8765
python run_backtest.py --workers 4
```

---

## 5. Evaluation

```bash
# v1.4 evaluation
python eval.py --dates 20251215,20251216,20251217,20251218 --version v1.4 --tca

# v1.3 comparison
python eval.py --dates 20251215,20251216,20251217,20251218 --version v1.3_stoploss --tca

# v1.0 baseline
python eval.py --dates 20251215,20251216,20251217,20251218 --version v1.0 --tca
```

---

## 6. Analysis Scripts

```bash
# Repair prior alignment
python training/analyze_repair_prior.py --results-dir results/v1.4 --dates 20251215,20251216,20251217,20251218

# Trigger penetration
python training/analyze_trigger_penetration.py --results-dir results/v1.4 --dates 20251215,20251216,20251217,20251218

# Pending-reprice failure analysis
python training/analyze_pending_reprice.py --results-dir results/v1.4 --dates 20251215,20251216,20251217,20251218
```

---

## 7. Acceptance Checklist

| Check | Command | Pass Condition |
|-------|---------|----------------|
| Safety | `validate_decision_log.py` | Zero overfill/negative-qty violations |
| Model reuse | Config inspection | All model paths point to v1.3 files |
| Completion | `eval.py` | Full completion rate >= v1.3 |
| Reprice penetration | `analyze_trigger_penetration.py` | CANCEL_AND_REPRICE chosen >= 2x v1.3 |
| Cross penetration | `analyze_trigger_penetration.py` | CANCEL_AND_CROSS chosen >= 50 |
| Fill progress | Decision log grep | `recent_fill_qty_10s` non-zero in fill windows |
| Progress shortfall | Decision log grep | `progress_shortfall` non-zero in repair rows |
| Pending lifecycle | `validate_decision_log.py` | Zero silent drops |
| Price preservation | `eval.py` | TWAP saving within 1bp of v1.3 |
