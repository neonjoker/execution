# Tasks: Adaptive TWAP v1 (Pulse)

**Input**: Design documents from `/specs/003-adaptive-twap-v1/`
**Prerequisites**: plan.md ✅, spec.md ✅, research.md ✅, data-model.md ✅, contracts/ ✅

**Organization**: Tasks are grouped by user story to enable independent implementation and testing.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies)
- **[Story]**: Which user story this task belongs to (US1–US4)

---

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: Create new directories, add adaptive config section, establish shared foundations.

- [X] T001 Create directory structure: `features/`, `models/`, `strategy/`, `training/`, `training/datasets/` under repo root (mkdir only, no code)
- [X] T002 Add `adaptive:` config section to `config/strategy.yaml` per research.md R-012 (all params with documented defaults; `enabled: false`)

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Core data structures and shared utilities that EVERY user story depends on.

**⚠️ CRITICAL**: No user story work can begin until this phase is complete.

- [X] T003 Implement `Action` dataclass and `ActionType` enum in `strategy/action_generator.py` (fields: `action_type`, `order_price`, `order_qty`, `price_minus_bid1_ticks`, `price_minus_ask1_ticks`, `wait_horizon_sec`; use `@dataclass` from stdlib — no logic yet, just the type definitions per data-model.md §2)
- [X] T004 Implement `StateBuilder` class in `features/state_builder.py` — `build(po, now, latest_tick, active_pending_qty, recent_trades, trading_date) -> dict | None` per contracts/internal_interfaces.md Contract 1 and data-model.md §1; tick_dict uses raw ×10000 price format (`bid_price`, `ask_price`, `bid_vol`, `ask_vol`) consistent with both hft_py engine callback and HDB SecurityTick numpy arrays; StateBuilder divides prices by 10000 internally; returns `None` if bid1/ask1 invalid

**Checkpoint**: `Action` dataclass importable; `StateBuilder.build()` returns valid dict given a mock tick snapshot with `bid_vol`/`ask_vol` fields.

---

## Phase 3: User Story 1 — 离线构造训练数据集 (Priority: P1) 🎯 MVP

**Goal**: Given real child orders parquet + HDB access, produce clean Fill and Drift training datasets with no future leakage.

**Independent Test**: Run `python training/build_fill_dataset.py --date 20251219` and `python training/build_drift_dataset.py --date 20251219`; inspect output parquets for correct columns, non-null state features, and valid label ranges.

### Implementation for User Story 1

- [X] T005 [P] [US1] Implement `training/build_fill_dataset.py` — DLL bootstrap + `from hdb import DB`; open `marketdata/tick_{date}` once per symbol; query `SecurityTick` (tick_times numpy array) and `SHStepTrade`/`SZStepTrade` (trade_times numpy array); use `np.searchsorted` for O(log N) tick lookup; build tick_dict with raw ×10000 prices via `.tolist()`; compute fill labels via StepTrade volume at matching prices in `[submit_sec, submit_sec+5]` (FR-004: for buy, count trades where `trade_price_raw ≤ order_price × 10000`; for sell, count where `trade_price_raw ≥ order_price × 10000`; cap at `order_qty`; skip `bs_flag=78` / `exec_type=67`); infer `is_aggressive` / `action_type` from price vs bid1/ask1; write to `training/datasets/fill_dataset_{date}.parquet` (schema per data-model.md §3)
- [X] T006 [P] [US1] Implement `training/build_drift_dataset.py` — same HDB access pattern as T005; for each parent order, generate 3-second decision points within execution window; use `np.searchsorted` for tick coverage count and mid lookup; compute `signed_drift_10s_bp = side_sign * (mid_{t+10s} - mid_t) / mid_t * 10000` using SecurityTick bid1/ask1 mean; drop samples crossing lunch break (11:30–13:00) or with insufficient tick coverage (< 2 ticks in window); write to `training/datasets/drift_dataset_{date}.parquet` (schema per data-model.md §4)
- [X] T007 [US1] Add post-build validation to both dataset builders: assert no feature column contains values from after `decision_time` / `submit_time`; print per-column null counts and label distribution summary; exit with error if > 10% rows dropped

**Checkpoint**: Both parquet files produced; `fill_prob_5s` ∈ {0,1}; `fill_ratio_5s` ∈ [0,1]; `signed_drift_10s_bp` has non-trivial variance; no feature column has timestamps after t0.

---

## Phase 4: User Story 2 — 离线训练 Fill 模型与 Drift 模型 (Priority: P1)

**Goal**: Train and save two XGBoost models, evaluate offline quality metrics, verify action bucket ordering.

**Independent Test**: Run `python training/train_fill_model.py` and `python training/train_drift_model.py`; confirm model files exist and eval metrics printed (AUC ≥ 0.6 for fill classifier; sign accuracy ≥ 52% for drift).

### Implementation for User Story 2

- [X] T008 [P] [US2] Implement `models/fill_model.py` — `FillModel` class per contracts/internal_interfaces.md Contract 3: `__init__(model_path)` loads joblib file (dict with `classifier`, `regressor`, `feature_columns`); `predict_batch(states, actions) -> list[dict]` builds DataFrame from state+action features, calls both models, computes `expected_fill_qty_5s = fill_prob * fill_ratio * order_qty`; graceful degradation (all zeros) if file missing or corrupt; `is_loaded` property
- [X] T009 [P] [US2] Implement `models/drift_model.py` — `DriftModel` class per contracts/internal_interfaces.md Contract 4: `__init__(model_path)` loads joblib file; `predict_batch(states) -> list[float]` builds DataFrame, returns `signed_drift_10s_bp` per state; graceful degradation (zeros) on failure; `is_loaded` property
- [X] T010 [US2] Implement `training/train_fill_model.py` — load all `training/datasets/fill_dataset_*.parquet`, date-based train/valid/test split (70/15/15), train `XGBClassifier` on `fill_prob_5s` and `XGBRegressor` on `fill_ratio_5s`, print AUC / logloss / fill_ratio MAE / RMSE on test set, verify action bucket ordering (AGGRESSIVE expected_fill > PASSIVE), save both models + `feature_columns` list + metadata to `models/fill_model_v1.1.pkl` via joblib
- [X] T011 [US2] Implement `training/train_drift_model.py` — load all `training/datasets/drift_dataset_*.parquet`, date-based split, train `XGBRegressor` on `signed_drift_10s_bp`, print MAE / sign accuracy / top-bottom-quartile spread on test set, save to `models/drift_model_v1.1.pkl` via joblib

**Checkpoint**: Both `.pkl` files present; `FillModel(path).predict_batch([state], [action])` returns dict with three keys; `DriftModel(path).predict_batch([state])` returns a float list.

---

## Phase 5: User Story 3 — 策略接入 adaptive 模式并回测 (Priority: P2)

**Goal**: Wire models and scoring into `twap_strategy.py`; adaptive mode selects best action each slot; baseline mode unchanged.

**Independent Test**: Run backtest with `adaptive.enabled: true` (models present) and verify results in `results/v1.1/`; then run with `adaptive.enabled: false` and verify results match v1.0.

### Implementation for User Story 3

- [X] T012 [P] [US3] Complete `strategy/action_generator.py` — `ActionGenerator` class per contracts/internal_interfaces.md Contract 2: `generate(state, po, shortfall, config) -> list[Action]`; computes `child_qty = round_lot(min(shortfall_budget, max_child_budget, liquidity_budget))` where `liquidity_budget = k_depth * opp_depth1 + k_flow * trade_volume_10s`; generates all 4 action types (PASSIVE_BEST, PASSIVE_IMPROVE, AGGRESSIVE_CROSS, AGGRESSIVE_PLUS) with correct prices relative to bid1/ask1 and 1-tick increments; returns `[]` if `child_qty < lot_size` or state is None
- [X] T013 [US3] Implement `strategy/action_scorer.py` — `ActionScorer` class per contracts/internal_interfaces.md Contract 5: `score_and_select_batch(orders) -> list[tuple]`; implement urgency_score formula (`w_u * urgency + w_l * schedule_lag + w_t * tail_proximity`); implement cost formula per research.md R-012 (`cost_passive_best_bp`, `cost_cross_bp`, `impact_bp`); implement fill_value and adverse_penalty; apply hard blocks (urgency thresholds); select highest-scoring unblocked action per order; emit decision log entries per data-model.md §5 to internal buffer
- [X] T014 [P] [US3] Implement decision log writer in `strategy/action_scorer.py` — buffered jsonl writer that flushes to `results/{version}/decision_log_{date}.jsonl` every N records (configurable) or on explicit `flush()`/`close()` call; writes full decision log record per data-model.md §5
- [X] T015 [US3] Modify `twap_strategy.py` — minimal invasive changes only: (1) in `__init__`: read `adaptive.enabled` from config, instantiate `StateBuilder`, `FillModel`, `DriftModel`, `ActionGenerator`, `ActionScorer`, and `self._pending_decisions: dict`; (2) in `_process_twap_slot`: add `if not self._adaptive:` guard around original logic, else build state + stash `(po, state, shortfall)` in `_pending_decisions`, return `cancels, None`; (3) in `_execute_strategy`: after per-order loop, if adaptive, call `scorer.score_and_select_batch()`, convert chosen actions to `_prepare_child_order()` calls per contracts/internal_interfaces.md Contract 6; (4) in `on_order_rsp`/shutdown: call `scorer.flush()` to flush decision log
- [X] T016 [US3] Update `config/strategy.yaml` version field to `v1.1` in the adaptive config copy; add `results/v1.1/` directory placeholder; ensure `adaptive.enabled: false` is the default so existing v1.0 runs are unaffected

**Checkpoint**: `adaptive.enabled: false` backtest produces identical results to v1.0; `adaptive.enabled: true` backtest completes without errors; `results/v1.1/decision_log_{date}.jsonl` exists and is valid jsonl.

---

## Phase 6: User Story 4 — 决策日志审查 (Priority: P2)

**Goal**: Verify decision log is complete and parseable; confirm blocked action markers are present when urgency thresholds are crossed.

**Independent Test**: After a single-day adaptive backtest, read the jsonl log and verify structure and content.

### Implementation for User Story 4

- [X] T017 [P] [US4] Add `state_summary` serialisation to `strategy/action_scorer.py` — extract and include the following fields in every decision log record: `completion_ratio`, `schedule_gap_ratio`, `time_ratio`, `urgency_score`, `spread_bp`, `imb_l1`, `ret_10s` (per data-model.md §5 `state_summary` block)
- [X] T018 [US4] Add post-backtest log validation script `training/validate_decision_log.py` — load `results/v1.1/decision_log_{date}.jsonl`, parse to DataFrame via `pd.json_normalize`, assert: every record has `chosen_action`; every candidate dict has `fill_hat`, `drift_hat`, `cost_hat_bp`, `total_score`, `blocked`; records with `urgency_score > high_threshold` have PASSIVE_BEST marked `blocked: true`; print summary statistics (action distribution, mean scores, block rates)

**Checkpoint**: `python training/validate_decision_log.py` exits 0 after adaptive backtest; action distribution and block rates print without errors.

---

## Phase 7: Polish & Cross-Cutting Concerns

**Purpose**: Baseline equivalence validation, archival setup, and config documentation.

- [X] T019 [P] Add `results/v1.1/` directory and copy `config/strategy.yaml` snapshot to `results/v1.1/strategy_v1.1.yaml` (archival plan per constitution Article VI)
- [X] T020 [P] Add `models/*.pkl` and `training/datasets/` to `.gitignore` (generated files; keep only source scripts and spec docs)
- [X] T021 Update `CLAUDE.md` commands section to include dataset construction and training commands for `003-adaptive-twap-v1`
- [X] T022 [MANUAL — requires HDB + engine] Run quickstart.md end-to-end validation: dataset construction → training → adaptive backtest → eval → log inspection; fix any runtime errors found

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup (Phase 1)**: No dependencies — start immediately
- **Foundational (Phase 2)**: Requires Phase 1 (T001, T002) — **BLOCKS all user stories**
- **US1 — Dataset Construction (Phase 3)**: Requires Phase 2 (T003, T004); HDB access via `hdb.DB` (see plan.md Data Access Architecture)
- **US2 — Model Training (Phase 4)**: Requires Phase 3 (T005, T006) for datasets; T008, T009 model wrappers can be written in parallel with Phase 3
- **US3 — Strategy Integration (Phase 5)**: Requires Phase 4 model wrappers (T008, T009); does NOT require trained model files (graceful degradation)
- **US4 — Decision Log Verification (Phase 6)**: Requires Phase 5 (T013, T014, T015)
- **Polish (Phase 7)**: Requires all user stories complete

### User Story Dependencies

```
Phase 1 (Setup)
    └── Phase 2 (Foundational: Action dataclass + StateBuilder with bid_vol/ask_vol)
            ├── Phase 3 (US1: Build datasets via hdb.DB)       ← P1, independent
            │       └── Phase 4 (US2: Train models) ← P1, depends on US1
            │                   ↓
            └── Phase 5 (US3: Strategy integration) ← P2, depends on model wrappers from US2
                        └── Phase 6 (US4: Log verify) ← P2, depends on US3
```

### HDB Access Requirements (US1)

Both dataset builders use:
```python
from hdb import DB   # NOT hft_py.hdb_api — that module does not exist
db = DB("D:/hdb_data")
hdb_file = db.open_file(f"marketdata/tick_{date_str}", mode="r")
# Query SecurityTick + SHStepTrade/SZStepTrade from same file
```
Tick dict passed to StateBuilder uses raw ×10000 price values (`.tolist()` of HDB uint32 arrays). StateBuilder handles `/10000` conversion internally. Field names: `bid_vol`, `ask_vol` (not `bid_size`/`ask_size`).

### Parallel Opportunities

- T005 and T006 (fill + drift dataset builders) can run in parallel — different output files
- T008 and T009 (fill + drift model wrappers) can run in parallel — different files
- T010 and T011 (training scripts) can run in parallel once datasets exist — different models
- T012 (action_generator) and T014 (decision log writer) can run in parallel with T013 (scorer)
- T017 and T018 (log validation) can start once T014 is in place
- T019 and T020 (archival + gitignore) are always parallel — independent files

---

## Parallel Execution Examples

### Parallel within US1 (after T003 + T004)

```text
Parallel:
  Task T005: build_fill_dataset.py (hdb.DB + StepTrade fill labels)
  Task T006: build_drift_dataset.py (hdb.DB + SecurityTick mid drift)
Then:
  Task T007: post-build validation (both datasets)
```

### Parallel within US2 (model wrappers first, then training)

```text
Parallel (can start with Phase 3 in progress):
  Task T008: models/fill_model.py wrapper
  Task T009: models/drift_model.py wrapper

Then parallel (after T005, T006, T008, T009):
  Task T010: train_fill_model.py
  Task T011: train_drift_model.py
```

### Parallel within US3 (after model wrappers ready)

```text
Parallel (action logic and log writer independent):
  Task T012: action_generator.py (candidate generation)
  Task T014: decision log writer in action_scorer.py

Then sequential:
  Task T013: action_scorer.py scoring + integration
  Task T015: twap_strategy.py minimal modifications
  Task T016: config version bump
```

---

## Implementation Strategy

### MVP First (US1 + US2 Only — Data Pipeline)

1. Complete Phase 1: Setup (T001–T002)
2. Complete Phase 2: Foundational (T003–T004)
3. Complete Phase 3: US1 Dataset Construction (T005–T007)
4. **STOP and VALIDATE**: Inspect parquets, confirm no leakage, verify HDB access works
5. Complete Phase 4: US2 Model Training (T008–T011)
6. **STOP and VALIDATE**: Check model metrics (AUC, sign accuracy)

### Full Adaptive Strategy (Add US3 + US4)

7. Complete Phase 5: US3 Strategy Integration (T012–T016)
8. **STOP and VALIDATE**: Run adaptive backtest, compare to baseline
9. Complete Phase 6: US4 Decision Log (T017–T018)
10. Complete Phase 7: Polish (T019–T022)

### Baseline Safety Net

At any point, set `adaptive.enabled: false` in `config/strategy.yaml` to revert to v1.0 behaviour. The adaptive code path is never executed when the flag is false.

---

## Notes

- All new Python files are pure modules (no side effects on import — no engine startup)
- `StateBuilder` is the single source of truth for feature computation (online and offline); never duplicate the logic
- All thresholds and weights live in `config/strategy.yaml` `adaptive:` section — zero hardcoded numbers in `.py` files
- On-timer batch inference: `score_and_select_batch()` takes all pending decisions at once — one `model.predict()` call total per timer tick
- Decision log: jsonl not CSV — append-friendly, no need to buffer full day in memory
- Tasks marked [P] operate on different files; they can be sent to parallel agent invocations via the Agent tool
- HDB field alignment: `bid_vol`/`ask_vol` confirmed in both `hft_py` engine callback (`SecutiryTickData`, `execution_strategy.py`) and HDB SecurityTick numpy dtype
- StepTrade fill labels (FR-004): count market volume at matching prices in 5s window, NOT total `filled_volume` from parquet
