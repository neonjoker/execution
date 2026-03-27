# Implementation Plan: Adaptive TWAP v1.2 (Ledger)

**Branch**: `004-adaptive-twap-v12` | **Date**: 2026-03-25 | **Spec**: [spec.md](spec.md)
**Input**: Feature specification from `/specs/004-adaptive-twap-v12/spec.md`

---

## Summary

Adaptive TWAP v1.2 (codename **Ledger**) upgrades the v1.1 adaptive execution system in four areas, applied in strict priority order:

1. **Inventory safety** — `InventoryLedger` + `OrderStateMachine` + `SafetyChecks` eliminate the overfill bug (completion_rate 100.4% observed in v1.1) by tracking cancel-pending quantities and enforcing `available_to_send = target − filled − working − cancel_pending ≥ 0` at all times.
2. **Unified action space** — extend `ActionGenerator` with keep/cancel/reprice candidates, enabling the decision loop to handle existing resting orders explicitly instead of ignoring them.
3. **Event-aware state** — extend `StateBuilder` with order-flow features (StepOrder) and resting-order lifecycle features, giving models the inputs they need for keep/cancel/reprice scoring.
4. **New models** — build `resting_order_keep_value` and `toxicity_drift_v2` datasets, train `RestingOrderKeepModel` and `ToxicityModel`, retrain `NewOrderFillModel` on extended features, wire into `ActionScorer`.

The plan is designed to be executed in phases where each phase is independently verifiable and gate-checked before proceeding.

---

## Technical Context

**Language/Version**: Python 3.x matching `../optimal_execution/.venv/`
**Primary Dependencies**: XGBoost, pandas, numpy, joblib, PyYAML — all in venv; `hft_py` (HDB access), `hdb` module via venv
**Storage**: Parquet for training datasets; `.pkl` (joblib) for model artifacts; JSONL for decision logs; YAML for config snapshots; SQLite for backtest engine (per-process isolation)
**Testing**: Manual validation scripts (`validate_decision_log.py`, `eval.py`); unit tests for `InventoryLedger` and `OrderStateMachine` state transitions
**Target Platform**: Windows (D:/GTHT/execution), Python subprocess per backtest date
**Project Type**: Quantitative strategy library + offline training pipeline
**Performance Goals**: Backtest throughput unchanged (parallel workers ≥ 4); model inference latency < 5ms per decision cycle (same as v1.1)
**Constraints**: Must not overwrite v1.1 results; must run under designated venv; no new external dependencies
**Scale/Scope**: ~10–50 parent orders per trading date; dataset construction across ~15 dates

---

## Constitution Check

| Article | Gate | Status |
|---------|------|--------|
| I — Baseline-First | Baseline TWAP v1.0 declared; improvement measured via `eval.py` TWAP saving vs VWAP benchmark; comparison against v1.1 and v1.0 | ✅ |
| II — Template | Parent: v1.1 (`003-adaptive-twap-v1`). Changed: `twap_strategy.py`, `strategy/action_scorer.py`, `strategy/action_generator.py`, `features/state_builder.py`. New: `execution/`, `features/market_event_builder.py`, `features/working_order_builder.py`, `models/resting_keep_model.py`, `models/toxicity_model.py`, dataset builders. Unchanged: `generate_parent_orders.py`, `eval.py`, `monitor/`, `run_backtest.py` | ✅ |
| III — Eval Plan | Post-run evaluation via `eval.py` (TWAP saving, completion, cancel ratio). Safety validation via extended `validate_decision_log.py`. Comparison vs v1.1 and baseline v1.0 | ✅ |
| IV — Environment | All execution under `../optimal_execution/.venv/Scripts/activate`. No alternative environment. | ✅ |
| V — Versioning | Version: `v1.2`, codename `Ledger`. Results in `results/v1.2/`. Model artifacts named `*_v1.2.pkl`. | ✅ |
| VI — Archival | `results/v1.2/strategy_v1.2.yaml` config snapshot; `results/v1.2/eval_summary.yaml`; model artifacts; dataset registry; status outcome field | ✅ |
| VII — README Rules | File lookup priority preserved; per-process DB isolation unchanged; subset workflow (`--orders-tag`) unmodified; versioned result storage enforced | ✅ |
| VIII — Future README | No new README additions conflict | ✅ |
| IX — Benchmark Delta | Primary: TWAP saving ≥ v1.1. Safety constraint (hard): completion_rate ≤ 100.0% (zero violations). Secondary constraints: cancel ratio ≤ 3× v1.1; child order count ≤ 150% of v1.1 | ✅ |

**All constitution gates pass. Proceeding to Phase 1 design.**

---

## Project Structure

### Documentation (this feature)

```text
specs/004-adaptive-twap-v12/
├── plan.md              # This file
├── research.md          # Phase 0 output
├── data-model.md        # Phase 1 output
├── quickstart.md        # Phase 1 output
├── contracts/
│   └── module-contracts.md
└── tasks.md             # Phase 2 output (/speckit.tasks)
```

### Source Code (repository root)

```text
execution/
├── twap_strategy.py              # Modified: integrate InventoryLedger + OrderStateMachine +
│                                 #           unified action space dispatch
├── config/
│   └── strategy.yaml             # Modified: version=v1.2, new adaptive params
│
├── execution/                    # NEW package
│   ├── __init__.py
│   ├── inventory_ledger.py       # InventoryLedger class (Contract 1)
│   ├── order_state_machine.py    # OrderStateMachine class (Contract 2)
│   └── safety_checks.py          # SafetyChecks class (Contract 3)
│
├── features/
│   ├── state_builder.py          # Modified: +resting order fields, +StepOrder min subset
│   ├── market_event_builder.py   # NEW: rolling StepOrder feature computation helper
│   └── working_order_builder.py  # NEW: resting order feature extraction helper
│
├── strategy/
│   ├── action_generator.py       # Modified: +WAIT/KEEP/CANCEL/CANCEL_AND_REPRICE types,
│   │                             #           +generate_unified() method, +cancel_target_cl_id field
│   └── action_scorer.py          # Modified: +RestingOrderKeepModel + ToxicityModel integration,
│                                 #           +unified scoring formula, +ledger in log
│
├── models/
│   ├── fill_model.py             # Unchanged interface; retrained model file v1.2
│   ├── drift_model.py            # Unchanged (v1.1 compatible; ToxicityModel is the v1.2 upgrade)
│   ├── resting_keep_model.py     # NEW (Contract 6)
│   └── toxicity_model.py         # NEW (Contract 7)
│
├── training/
│   ├── build_fill_dataset.py     # Unchanged (v1.1)
│   ├── build_new_order_fill_v2.py    # NEW: enhanced fill dataset with event-stream features
│   ├── build_resting_keep_dataset.py # NEW: resting order keep-value dataset
│   ├── build_toxicity_dataset_v2.py  # NEW: toxicity dataset with microprice drift labels
│   ├── train_fill_model.py       # Unchanged interface; re-run with v1.2 dataset
│   ├── train_resting_keep_model.py   # NEW: train RestingOrderKeepModel
│   ├── train_toxicity_model.py       # NEW: train ToxicityModel
│   └── validate_decision_log.py  # Modified: +v1.2 safety invariant checks
│
└── results/
    └── v1.2/                     # New versioned results directory
        ├── strategy_v1.2.yaml    # Config snapshot
        ├── results_{date}.yaml   # Per-date backtest results
        ├── eval_summary.yaml     # Aggregated evaluation
        ├── decision_log_{date}.jsonl
        └── safety_report_{date}.json
```

**Structure Decision**: Single project, extending the existing v1.1 flat layout. New `execution/` package is the only new top-level package; all other additions are new files within existing packages.

---

## Phase 1: Inventory Safety (Gate A)

**Goal**: Eliminate overfill. No model changes. Safety gate must pass before Phase 2.

### P1.1 — `InventoryLedger` class

**File**: `execution/inventory_ledger.py`

Implements Contract 1. Key design points:
- Single-instance per parent order, created in `TwapStrategy.__init__` for each `oid`
- `on_order_sent()` is called **before** `td_order`; raises `ValueError` if quantity not available
- Cancel-pending tracking: when `on_cancel_requested()` is called, `live_working_qty` is reduced by the remaining qty of that child order and `cancel_pending_qty` is increased
- `assert_invariants()` called after every update in debug mode; can be disabled in production via config flag

**Test**: standalone unit test — create ledger, simulate fill/cancel sequences, verify all invariants hold and `completion_rate` never exceeds 1.0.

### P1.2 — `OrderStateMachine` class

**File**: `execution/order_state_machine.py`

Implements Contract 2. Key design points:
- Stores per-child-order `ChildOrderInfo` dataclass with all fields from data-model.md §2
- `get_resting_order_features()` extracts the resting order feature dict (data-model.md §3e) from the first WORKING child order for a parent order; returns `{'active_order_exists': 0}` if none
- Duplicate TERMINAL transitions are silently ignored (idempotent)
- `get_active_orders()` returns list of WORKING + CANCEL_REQUESTED orders for a parent

**Test**: standalone unit test — simulate full order lifecycle including partial fill during cancel, verify state transitions and feature extraction.

### P1.3 — `SafetyChecks` class

**File**: `execution/safety_checks.py`

Implements Contract 3. Static methods only (no state). Filter rules applied in the order documented in the contract. `blocked_reasons` dict maps action_type to human-readable reason string.

### P1.4 — Integrate into `twap_strategy.py`

**Minimal invasive changes:**
1. In `__init__`: create `self._ledgers: Dict[str, InventoryLedger]` and `self._state_machine: OrderStateMachine` (shared across all parent orders).
2. In the order placement path: call `ledger.on_order_sent(cl_id, qty)` before `td_order`; if it raises, log and fall back to WAIT.
3. In `on_order_trade` (fill callback): call `ledger.on_fill()` and `state_machine.record_fill()`.
4. In cancel dispatch: call `ledger.on_cancel_requested()` and `state_machine.request_cancel()`.
5. In cancel confirmation callback: call `ledger.on_cancel_confirmed()` and `state_machine.confirm_cancel()`.
6. In `_active_pending_volume()`: delegate to `ledger.live_working_qty + ledger.cancel_pending_qty` (or keep for backward compat, add assertion).
7. The tail-phase shortfall calculation must use `ledger.available_to_send_qty` as the hard cap.

**What is NOT changed in Phase 1**: action generator, action scorer, state builder, models.

### P1 — Gate A Validation

```bash
# Activate venv
D:/GTHT/optimal_execution/.venv/Scripts/activate

# Run single-date backtest with v1.2 (safety only, adaptive enabled with v1.1 models)
python run_backtest.py --workers 4

# Validate safety invariants
python training/validate_decision_log.py --date 20251219 --results-dir results/v1.2

# Check completion rates via eval
python eval.py
```

**Gate A passes when**: `validate_decision_log.py` reports 0 safety violations across all dates; `eval.py` shows 0 parent orders with `completion_rate > 1.000`.

---

## Phase 2: Event-Aware State Extension (Gate B)

**Goal**: Extend `StateBuilder` with order-flow and resting-order features. No model changes.

### P2.1 — `market_event_builder.py`

**File**: `features/market_event_builder.py`

Helper module that maintains a per-symbol rolling buffer of 逐笔委托 (StepOrder) and 逐笔成交 (StepTrade) events. On each `on_timer` call, computes the order-flow and cancel-flow fields in data-model.md §3d over the 3-second window:
- `add_buy_volume_3s`, `add_sell_volume_3s`, `cancel_buy_volume_3s`, `cancel_sell_volume_3s`, `cancel_to_add_ratio_3s`

**Integration**: Both `.zc` and `.zw` subscriptions are already in `twap_strategy.py`. Both channels deliver `on_t2t_tick(tick_data, user_data)` callbacks carrying a mixed stream of 逐笔委托 and 逐笔成交. The handler must branch on `tick_data['type']`:

```python
def on_t2t_tick(self, tick_data, user_data):
    ttype = int(tick_data.get('type', 49))  # 48 = 委托, 49 = 成交
    symbol = ...  # decode from tick_data['symbol']

    if ttype == 48:   # 逐笔委托 — HDB: SHStepOrder / SZStepOrder
        # SH: ord_type 65='A' add, 68='D' delete
        # SZ: all type==48 are add orders (cancels come via type==49 trade_flag='4')
        self._market_event_builder.on_step_order(symbol, tick_data)

    elif ttype == 49:  # 逐笔成交 — HDB: SHStepTrade / SZStepTrade
        trade_flag = tick_data.get('trade_flag', 0)
        if symbol.startswith('SZ.') and chr(int(trade_flag)) == '4':
            # SZ cancel record — route to cancel-flow buffer, NOT trade-flow
            self._market_event_builder.on_sz_cancel(symbol, tick_data)
        else:
            # Normal trade
            self._market_event_builder.on_step_trade(symbol, tick_data)
```

**Offline correspondence**: The dataset builders MUST apply the same branching logic when reading `SHStepOrder`/`SZStepOrder` and `SHStepTrade`/`SZStepTrade` from HDB, so that computed feature values are identical to what the online handler would produce for the same market events. In particular, SZ cancel rows (trade_flag=='4') in `SZStepTrade` must be routed to cancel-flow, not trade-flow, both online and offline.

### P2.2 — `working_order_builder.py`

**File**: `features/working_order_builder.py`

Stateless helper that extracts resting-order feature dict from `OrderStateMachine.get_resting_order_features()`. This is a thin wrapper that handles the case where no active order exists (returns zero-filled fields with `active_order_exists = 0`).

### P2.3 — `StateBuilder` extension

**File**: `features/state_builder.py`

Extend `build()` signature:
```python
def build(
    self,
    po,
    now: datetime,
    latest_tick: dict,
    ledger: InventoryLedger,           # NEW
    state_machine: OrderStateMachine,  # NEW
    recent_trades: list[dict],
    recent_orders: list[dict],         # NEW: StepOrder events in rolling window
    trading_date: datetime,
) -> Optional[dict]:
```

New field groups added to returned state dict:
- §3b (ledger summary): populated from `ledger.summary()`
- §3c (extended trade-flow): `trade_count_3s`, `trade_count_5s`, `signed_trade_imb_1s`, `signed_trade_imb_5s`, `avg_trade_price_dev_mid_3s`
- §3d (order-flow): populated from `market_event_builder`
- §3e (resting order): populated from `state_machine.get_resting_order_features()`
- §3f (regime): `tail_window_flag`, `pre_lunch_flag`, `post_lunch_flag`, `microprice_minus_mid_bp`

**Backward compatibility**: The extended signature adds new parameters with defaults. The existing `build()` callers (including offline dataset builders) must be updated to pass the new parameters.

### P2 — Gate B Validation

Run backtest and inspect decision log:
- Verify `active_order_exists` field is present in `state_summary` of log entries
- Verify `signed_trade_imb_3s` and `add_buy_volume_3s` are populated (non-null) during trading hours
- Verify ledger fields appear in all log entries

---

## Phase 3: Unified Action Space (Gate C)

**Goal**: Wire up keep/cancel/reprice actions in the online decision loop.

### P3.1 — Extend `ActionType` and `Action`

**File**: `strategy/action_generator.py`

- Add new `ActionType` constants: `WAIT`, `PLACE_PASSIVE_BEST`, `PLACE_PASSIVE_IMPROVE`, `PLACE_AGGRESSIVE_CROSS`, `KEEP_EXISTING`, `CANCEL_EXISTING`, `CANCEL_AND_REPRICE_PASSIVE`, `CANCEL_AND_CROSS`
- (Existing constants `PASSIVE_BEST`, `PASSIVE_IMPROVE`, `AGGRESSIVE_CROSS`, `AGGRESSIVE_PLUS` retained as aliases for v1.1 compatibility)
- Add `cancel_target_cl_id: Optional[str] = None` field to `Action` dataclass

### P3.2 — `generate_unified()` method

**File**: `strategy/action_generator.py`

Implements Contract 4. Dispatches based on `active_order_exists`:
- No resting order: returns `[WAIT, PLACE_PASSIVE_BEST, PLACE_PASSIVE_IMPROVE, PLACE_AGGRESSIVE_CROSS]`
- Resting order: returns `[WAIT, KEEP_EXISTING, CANCEL_EXISTING, CANCEL_AND_REPRICE_PASSIVE, CANCEL_AND_CROSS]` where CANCEL_* actions carry `cancel_target_cl_id` from the active child order

### P3.3 — Update `ActionScorer` for unified actions

**File**: `strategy/action_scorer.py`

Extend `score_and_select_batch()` per Contract 5:
- **Phase 3 only** (before new models are trained): score `KEEP_EXISTING` with a simple heuristic: `score = keep_fill_urgency_proxy` (use resting order age and `is_still_best` as a simple proxy). This is explicitly a placeholder that is replaced in Phase 5.
- Score `CANCEL_*` actions with the repriced-action fill value minus `churn_penalty`.
- Score `WAIT` with a fixed configurable value (default 0.0).
- Apply `SafetyChecks.filter_actions()` before scoring.
- Log the unified entry format (data-model.md §6).

### P3.4 — Dispatch in `twap_strategy.py`

In the adaptive `on_timer` path:
```python
state = self._state_builder.build(..., ledger=self._ledgers[oid],
                                       state_machine=self._state_machine, ...)
candidates = self._action_generator.generate_unified(state, po, self._ledgers[oid],
                                                     self._state_machine, adap_cfg)
# SafetyChecks applied inside ActionScorer (or here before passing to scorer)
results = self._scorer.score_and_select_batch([(oid, po, state, candidates, ledger.summary())], now)
chosen_action = results[0][1]
self._execute_action(oid, chosen_action)  # new helper method
```

The `_execute_action()` helper dispatches:
- `WAIT` / `KEEP_EXISTING`: no API call
- `PLACE_*`: existing `td_order` path (with ledger.on_order_sent pre-check)
- `CANCEL_EXISTING`: `td_cancel_order(cancel_target_cl_id)` + `ledger.on_cancel_requested` + `state_machine.request_cancel`
- `CANCEL_AND_REPRICE_*`: cancel then queue re-place for next slot (or same slot if immediate)

### P3 — Gate C Validation

Run backtest and parse decision log:
```bash
python training/validate_decision_log.py --date 20251219 --results-dir results/v1.2
```
- Verify non-zero occurrences of `KEEP_EXISTING`, `CANCEL_EXISTING`, `CANCEL_AND_REPRICE_PASSIVE` in log
- Verify action distribution is not >90% concentrated on one type
- Verify safety report still shows 0 violations (Gate A must remain satisfied)

---

## Phase 4: Offline Dataset Construction

**Goal**: Build the three new v1.2 training datasets.

### P4.1 — `build_new_order_fill_v2.py`

**File**: `training/build_new_order_fill_v2.py`

Enhancement of `build_fill_dataset.py`. Key changes:
- Uses `StateBuilder` with the extended v1.2 signature (requires StepOrder data from HDB)
- Adds labels: `fill_qty_10s`, `marketable_fill_proxy_1s`, `marketable_fill_proxy_3s`
- Outputs columns matching data-model.md §5a

Reuses the same per-symbol HDB read pattern: read `SecurityTick`, `StepTrade`, `StepOrder` once per symbol/date, then iterate over child orders for that symbol.

```bash
python training/build_new_order_fill_v2.py \
  --dates 20251215,20251216,20251217,20251218,20251219 \
  --workers 4
```

### P4.2 — `build_resting_keep_dataset.py`

**File**: `training/build_resting_keep_dataset.py`

New dataset builder. Algorithm per date:
1. Read `SecurityTick`, `StepTrade`, `StepOrder` once per symbol.
2. Read child order records from v1.1 decision log or a dedicated order log.
3. For each child order:
   a. Sample observation points: every 2 seconds from `submit_ts` to `terminal_ts`.
   b. At each observation point: compute v1.2 state dict + resting-order features.
   c. Compute labels: look forward 3s and 5s from observation point in the `StepTrade` data, count fills that would have occurred if the order remained at its price.
4. Append all rows, output Parquet.

```bash
python training/build_resting_keep_dataset.py \
  --dates 20251215,20251216,20251217,20251218,20251219 \
  --workers 4
```

### P4.3 — `build_toxicity_dataset_v2.py`

**File**: `training/build_toxicity_dataset_v2.py`

Enhancement of `build_drift_dataset.py`. Key changes:
- Primary label: `adverse_selection_bp` (signed microprice drift 5s, side-adjusted)
- Secondary label: `signed_microprice_drift_5s_bp` (unsigned direction)
- Adds v1.2 state fields (order-flow features, regime)

```bash
python training/build_toxicity_dataset_v2.py \
  --dates 20251215,20251216,20251217,20251218,20251219 \
  --workers 4
```

### P4 — Dataset Validation

For each output Parquet:
- Verify non-empty, all required columns present
- Verify `observation_ts < label_computed_from_ts` (no future leakage)
- Verify date-based train/val/test split is chronological
- Check label distribution is not degenerate (not >80% zero for toxicity)

---

## Phase 5: Model Training and Integration

**Goal**: Train new models and wire into online scorer.

### P5.1 — Train `RestingOrderKeepModel`

**File**: `training/train_resting_keep_model.py`

XGBoost regressor (same framework as v1.1 FillModel). Input features: all fields from data-model.md §3e + parent order state + market event features. Target: `keep_fill_qty_5s`. Train classifier for `keep_fill_prob_5s` separately.

```bash
python training/train_resting_keep_model.py \
  --dataset-glob "training/datasets/resting_keep_*.parquet" \
  --output models/resting_keep_model_v1.2.pkl
```

Validation target (SC-010): top vs bottom quartile `keep_fill_prob_5s` distributions must be distinguishable.

### P5.2 — Train `ToxicityModel`

**File**: `training/train_toxicity_model.py`

XGBoost regressor. Target: `adverse_selection_bp`. Input: market event features + regime features (no resting-order features).

```bash
python training/train_toxicity_model.py \
  --dataset-glob "training/datasets/toxicity_v2_*.parquet" \
  --output models/toxicity_model_v1.2.pkl
```

Validation target (SC-011): top vs bottom decile realized drift difference must be significant.

### P5.3 — Retrain `NewOrderFillModel`

Re-run existing `train_fill_model.py` with v1.2 dataset (extended features). Output: `models/fill_model_v1.2.pkl`.

```bash
python training/train_fill_model.py \
  --dataset-glob "training/datasets/new_order_fill_v2_*.parquet" \
  --output models/fill_model_v1.2.pkl
```

Validation target (SC-009): AUC ≥ 0.81 on held-out test dates.

### P5.4 — Update `ActionScorer` with real models

Replace Phase 3 heuristic scoring for `KEEP_EXISTING` with:
- `RestingOrderKeepModel.predict_batch()` for keep-fill value
- `ToxicityModel.predict_batch()` for adverse-selection penalty

Update `config/strategy.yaml` to point to v1.2 model paths:
```yaml
version: v1.2
adaptive:
  fill_model_path: models/fill_model_v1.2.pkl
  resting_keep_model_path: models/resting_keep_model_v1.2.pkl
  toxicity_model_path: models/toxicity_model_v1.2.pkl
```

### P5 — Gate D Validation (Model Quality)

Check offline metrics for each model. Gate passes when SC-009, SC-010, SC-011 all satisfied.

---

## Phase 6: Full Integration Backtest and Acceptance

**Goal**: Run full multi-date backtest with all v1.2 components and validate all four acceptance tiers.

### P6.1 — Enable v1.2 in config

```yaml
# config/strategy.yaml
version: v1.2
adaptive:
  enabled: true
  fill_model_path: models/fill_model_v1.2.pkl
  resting_keep_model_path: models/resting_keep_model_v1.2.pkl
  toxicity_model_path: models/toxicity_model_v1.2.pkl
  # New scoring weights
  w_fill: 1.2
  w_keep: 1.0
  w_adverse: 0.8
  w_cost: 0.8
  churn_penalty: 0.3
  wait_score: 0.0
  cancel_cost: 0.1
```

### P6.2 — Run backtest

```bash
# Check monitor first
curl -s http://localhost:8765/health

# If monitor running:
set MONITOR_SERVER_URL=http://localhost:8765
python run_backtest.py --workers 4

# If not running:
python run_backtest.py --workers 4
```

### P6.3 — Validate all tiers in order

**Tier 1 — Safety:**
```bash
python training/validate_decision_log.py --date 20251219 --results-dir results/v1.2
# Repeat for all backtest dates
```

**Tier 2 — Behaviour:**
Parse decision logs and compute:
- Frequency of each action type
- Rate of KEEP/CANCEL/REPRICE when `active_order_exists = 1`
- Rate of REPRICE/CANCEL when `is_still_best = 0`

**Tier 3 — Prediction quality:**
Already validated in Phase 5.

**Tier 4 — Execution quality:**
```bash
python eval.py
```
Compare TWAP saving, completion, cancel ratio, child order count vs v1.1 baseline.

### P6.4 — Archive

```bash
# Save config snapshot
cp config/strategy.yaml results/v1.2/strategy_v1.2.yaml
```

Document status: `promoted` (if all gates pass) or `fail` (with failure mode noted).

---

## Complexity Tracking

No constitution gate violations. No complexity justification required.

---

## Implementation Order (Summary)

```
Phase 1: InventoryLedger + OrderStateMachine + SafetyChecks → Gate A (safety)
Phase 2: StateBuilder extension + event-stream features → Gate B (state fields populated)
Phase 3: Unified action space (ActionGenerator + ActionScorer) → Gate C (keep/cancel decisions appear)
Phase 4: Three dataset builders → datasets ready
Phase 5: Train 3 models → Gate D (model quality targets met)
Phase 6: Full integration backtest → all 4 acceptance tiers
```

Each phase is independently verifiable. Phases 1–3 require no offline training. The safety gate (Phase 1) can be validated before any other work.
