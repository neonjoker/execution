# Tasks: Adaptive TWAP v1.2 (Ledger)

**Input**: Design documents from `/specs/004-adaptive-twap-v12/`
**Prerequisites**: plan.md ✅ spec.md ✅ research.md ✅ data-model.md ✅ contracts/module-contracts.md ✅

**Tests**: No standalone test files requested. Validation is performed via existing backtest + `validate_decision_log.py` + `eval.py` as specified in the acceptance criteria.

**Organization**: 8 phases — Setup → Foundational → US1 (Safety) → US2 (Action Space) → US3 (Event State) → US4 (Datasets & Models) → US5 (Logs) → Polish

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no shared state dependencies)
- **[US#]**: User story from spec.md (US1–US5)

---

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: Create new package skeletons so import paths work before any implementation begins.

- [X] T001 Create `execution/` Python package with `execution/__init__.py` (empty, enables `from execution.inventory_ledger import InventoryLedger` imports)
- [X] T002 [P] Add `features/market_event_builder.py` stub — module-level docstring, empty class `MarketEventBuilder` with `pass` body, to establish import path
- [X] T003 [P] Add `features/working_order_builder.py` stub — module-level docstring, empty class `WorkingOrderBuilder` with `pass` body

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Config and validation baseline needed before any user story work is independently testable.

**⚠️ CRITICAL**: Phase 3 (US1) validation requires T005. T004 must be done before the final integration backtest in Phase 8.

- [X] T004 Bump `config/strategy.yaml` `version:` field from `v1.1` to `v1.2`; add stub entries under `adaptive:` for `resting_keep_model_path`, `toxicity_model_path`, `w_keep`, `w_adverse`, `churn_penalty`, `wait_score`, `cancel_cost` (all with placeholder values; exact values set in T034)
- [X] T005 Extend `training/validate_decision_log.py` to parse v1.2 ledger fields from decision log entries — add functions `check_ledger_invariants()` and `check_completion_rates()` that read `ledger.cum_filled_qty`, `ledger.live_working_qty`, `ledger.cancel_pending_qty`, `ledger.available_to_send_qty` from each JSONL record and flag any violation of SC-001 through SC-004; these functions must not require market data access

**Checkpoint**: Foundation ready — US1 can now be implemented and Gate A validation can run.

---

## Phase 3: User Story 1 — Execution Never Overfills (Priority: P1) 🎯 MVP

**Goal**: Zero overfill across all parent orders. `completion_rate <= 1.000` enforced by strict ledger accounting, regardless of cancel-timing races or tail-phase behaviour.

**Independent Test**: Run `python run_backtest.py --workers 4` then `python training/validate_decision_log.py --date <DATE> --results-dir results/v1.2` → must report 0 safety violations on every date.

### Implementation for User Story 1

- [X] T006 [US1] Implement `InventoryLedger` class in `execution/inventory_ledger.py` per Contract 1 — fields: `target_qty`, `cum_filled_qty`, `live_working_qty`, `cancel_pending_qty`, `available_to_send_qty`; methods: `on_order_sent()` (raises `ValueError` if qty > available), `on_order_working()`, `on_cancel_requested()`, `on_cancel_confirmed()`, `on_fill()`, `on_order_rejected()`, `summary()`, `assert_invariants()`; property `completion_rate`
- [X] T007 [US1] Implement `OrderStateMachine` class in `execution/order_state_machine.py` per Contract 2 — states: `SUBMITTED`, `WORKING`, `CANCEL_REQUESTED`, `TERMINAL`; methods: `register()`, `transition_to_working()`, `request_cancel()`, `record_fill()` (returns True if terminal), `confirm_cancel()`, `confirm_reject()`, `get_state()`, `get_order_info()`, `get_active_orders()`, `get_resting_order_features()`; TERMINAL transitions are idempotent
- [X] T008 [P] [US1] Implement `SafetyChecks` class in `execution/safety_checks.py` per Contract 3 — static methods only: `filter_actions()` applies 6 filter rules in order (risk_check_fail → cancel_pending > 0 → available < lot_size → completion >= 1 → no-resting blocks keep/cancel → resting blocks place) and returns `(legal_actions, blocked_reasons)` dict; `clip_order_qty()`; `pre_submission_check()`
- [X] T009 [US1] Integrate `InventoryLedger` and `OrderStateMachine` into `twap_strategy.py` `__init__` — add `self._ledgers: Dict[str, InventoryLedger]` (one per parent order id, keyed by `oid`) and `self._state_machine = OrderStateMachine()`; both created after parent orders are loaded
- [X] T010 [US1] Wire ledger update calls into `twap_strategy.py` order lifecycle callbacks — in order placement path call `ledger.on_order_sent(cl_id, qty)` before `td_order`; on fill callback call `ledger.on_fill(cl_id, fill_qty)`; on cancel dispatch call `ledger.on_cancel_requested(cl_id)`; on cancel confirmation call `ledger.on_cancel_confirmed(cl_id, cancelled_qty)`; on rejection call `ledger.on_order_rejected(cl_id, qty)`
- [X] T011 [US1] Wire `OrderStateMachine` calls into `twap_strategy.py` order lifecycle — `state_machine.register()` at order creation; `state_machine.transition_to_working()` on acknowledgement; `state_machine.request_cancel()` when cancel is sent; `state_machine.record_fill()` on fill; `state_machine.confirm_cancel()` on cancel confirmation; `state_machine.confirm_reject()` on rejection
- [X] T012 [US1] Apply `available_to_send_qty` hard cap in all order placement paths in `twap_strategy.py` — both normal TWAP path and tail-phase path must call `SafetyChecks.clip_order_qty(raw_qty, ledger, lot_size)` before any `td_order` call; add `SafetyChecks.pre_submission_check()` as the final gate immediately before each `td_order` call; if check fails, log and skip the order
- [X] T013 [US1] Update decision log emission in `strategy/action_scorer.py` to include `ledger` summary field — the `score_and_select_batch()` call site must pass `ledger.summary()` so every log entry has `ledger.cum_filled_qty`, `ledger.live_working_qty`, `ledger.cancel_pending_qty`, `ledger.available_to_send_qty` (matching the v1.2 JSONL schema in data-model.md §6)

**Checkpoint**: Gate A — run backtest + `validate_decision_log.py`. Must report 0 violations. This is the unconditional safety gate. Do not proceed to Phase 4 if any violation remains.

---

## Phase 4: User Story 2 — Unified Action Selection Covering Resting Orders (Priority: P2)

**Goal**: When a resting order is active, the decision loop explicitly evaluates `KEEP_EXISTING`, `CANCEL_EXISTING`, `CANCEL_AND_REPRICE_PASSIVE`, and `CANCEL_AND_CROSS` in addition to `WAIT`. Decision log shows non-zero frequency for each type when resting orders exist.

**Independent Test**: Run backtest → parse `results/v1.2/decision_log_<date>.jsonl` → verify `KEEP_EXISTING`, `CANCEL_EXISTING`, `CANCEL_AND_REPRICE_PASSIVE` appear at non-zero frequency in cycles where a resting order was active; verify no single action type exceeds 90% of all cycles.

### Implementation for User Story 2

- [X] T014 [US2] Extend `ActionType` class in `strategy/action_generator.py` — add constants `WAIT`, `PLACE_PASSIVE_BEST`, `PLACE_PASSIVE_IMPROVE`, `PLACE_AGGRESSIVE_CROSS`, `KEEP_EXISTING`, `CANCEL_EXISTING`, `CANCEL_AND_REPRICE_PASSIVE`, `CANCEL_AND_CROSS`; retain existing `PASSIVE_BEST`, `PASSIVE_IMPROVE`, `AGGRESSIVE_CROSS`, `AGGRESSIVE_PLUS` as backward-compat aliases; update `ALL` list
- [X] T015 [P] [US2] Add `cancel_target_cl_id: Optional[str] = None` field to `Action` dataclass in `strategy/action_generator.py`; update docstring to document meaning (cl_id of child order to cancel; None for non-cancel actions)
- [X] T016 [US2] Implement `generate_unified()` method on `ActionGenerator` in `strategy/action_generator.py` per Contract 4 — if `state_machine.get_active_orders(oid)` returns empty list: yield `WAIT` + `PLACE_PASSIVE_BEST` + `PLACE_PASSIVE_IMPROVE` + `PLACE_AGGRESSIVE_CROSS` (quantities from existing `generate()` logic, clipped by `SafetyChecks.clip_order_qty()`); if active resting order exists: yield `WAIT` + `KEEP_EXISTING` + `CANCEL_EXISTING` + `CANCEL_AND_REPRICE_PASSIVE` + `CANCEL_AND_CROSS` (CANCEL_* carry `cancel_target_cl_id` of the active child order; CANCEL_AND_* quantities computed for the repriced action)
- [X] T017 [US2] Extend `ActionScorer.score_and_select_batch()` in `strategy/action_scorer.py` per Contract 5 — apply `SafetyChecks.filter_actions()` before scoring; score `KEEP_EXISTING` with heuristic: `keep_score = w_keep * (1.0 - active_order_price_offset_ticks * 0.1) * (1.0 if is_still_best else 0.5)` (placeholder until real model wired in T033); score `CANCEL_*` as repriced-PLACE value minus `churn_penalty`; score `WAIT` as fixed `wait_score`; score `PLACE_*` using existing Fill + Drift formula; include `blocked_actions` and `block_reasons` from SafetyChecks in every log entry
- [X] T018 [US2] Implement `_execute_action()` helper method in `twap_strategy.py` — dispatches on `chosen_action.action_type`: `WAIT` and `KEEP_EXISTING` → no API call; `CANCEL_EXISTING` → call `td_cancel_order(cancel_target_cl_id)` then `ledger.on_cancel_requested()` + `state_machine.request_cancel()`; `CANCEL_AND_REPRICE_*` → cancel first, set a pending-reprice flag for next slot; `PLACE_*` → existing `td_order` path with pre-submission ledger check
- [X] T019 [US2] Update `twap_strategy.py` adaptive `on_timer` path to call `generate_unified(state, po, ledger, state_machine, adap_cfg)` instead of `generate(state, po, shortfall, config)` and pass the results through `score_and_select_batch()` then `_execute_action()`

**Checkpoint**: Gate C — parse decision log for one backtest date. Confirm KEEP/CANCEL/REPRICE appear at non-zero rate when `active_order_exists` was true; confirm action distribution < 90% concentration; confirm Gate A still holds (no new safety violations introduced).

---

## Phase 5: User Story 3 — Event-Aware Decision State (Priority: P3)

**Goal**: Decision state includes rolling order-flow (逐笔委托) and cancel-flow features computed from `on_t2t_tick` type==48 events, plus resting-order lifecycle features. Offline dataset builders use identical computation logic from HDB `SHStepOrder`/`SZStepOrder`.

**Independent Test**: After backtest, inspect decision log entries — verify `add_buy_volume_3s`, `cancel_buy_volume_3s`, `is_still_best`, `active_order_age_sec` fields are populated (non-null, non-zero during active trading hours) in `state_summary` for at least 95% of decision points.

### Implementation for User Story 3

- [X] T020 [US3] Implement `MarketEventBuilder` class in `features/market_event_builder.py` — per-symbol rolling deque buffers (60s max) for `step_orders` and `step_trades`; methods: `on_step_order(symbol, tick_data)` (routes SH ord_type 65='A'/'D'; SZ all type==48 treated as add), `on_step_trade(symbol, tick_data)` (normal trades, excluding SZ trade_flag=='4'), `on_sz_cancel(symbol, tick_data)` (SZ type==49 trade_flag=='4' → cancel buffer); method `get_features(symbol, now)` returns dict with `add_buy_volume_3s`, `add_sell_volume_3s`, `cancel_buy_volume_3s`, `cancel_sell_volume_3s`, `cancel_to_add_ratio_3s`; reset buffers on session boundaries (lunch break, market open)
- [X] T021 [US3] Extend (or implement) `on_t2t_tick(self, tick_data, user_data)` in `twap_strategy.py` — decode `symbol` from `tick_data['symbol']`; read `ttype = int(tick_data.get('type', 49))`; branch: `ttype == 48` → `self._market_event_builder.on_step_order(symbol, tick_data)`; `ttype == 49` and `symbol.startswith('SZ.')` and `chr(int(tick_data.get('trade_flag', 0))) == '4'` → `self._market_event_builder.on_sz_cancel(symbol, tick_data)`; else → `self._market_event_builder.on_step_trade(symbol, tick_data)` AND update existing `_trade_buffer` (preserve v1.1 trade buffering)
- [X] T022 [P] [US3] Implement `WorkingOrderBuilder` class in `features/working_order_builder.py` — thin wrapper around `OrderStateMachine.get_resting_order_features(parent_order_id, now, tick)`; handles missing-tick case by returning `{'active_order_exists': 0}` with all other resting-order fields zeroed; documents field meanings from data-model.md §3e
- [X] T023 [US3] Extend `StateBuilder.build()` in `features/state_builder.py` — add parameters `ledger: InventoryLedger`, `state_machine: OrderStateMachine`, `recent_orders: list[dict]` with defaults `None` for backward compat; when provided: append §3b ledger summary fields from `ledger.summary()`; append §3c extended trade-flow fields (`trade_count_3s/5s`, `signed_trade_imb_1s/5s`, `avg_trade_price_dev_mid_3s`) from `recent_orders`; append §3d order-flow fields from `recent_orders` using same SH/SZ routing as `MarketEventBuilder`; append §3e resting-order fields from `state_machine.get_resting_order_features()`; append §3f regime fields (`tail_window_flag`, `pre_lunch_flag`, `post_lunch_flag`, `microprice_minus_mid_bp`)
- [X] T024 [US3] Update `twap_strategy.py` adaptive `on_timer` path to pass `ledger`, `state_machine`, and `self._market_event_builder.get_order_events(symbol, now)` to `StateBuilder.build()`; also instantiate `self._market_event_builder = MarketEventBuilder()` in `__init__` alongside other adaptive modules

**Checkpoint**: Gate B — run backtest, inspect decision log. Verify event-stream feature fields are populated in state_summary. Verify Gate A still holds.

---

## Phase 6: User Story 4 — New Training Datasets and Models (Priority: P4)

**Goal**: Three new Parquet datasets built from HDB (`new_order_fill_v2`, `resting_order_keep_value`, `toxicity_drift_v2`); `RestingOrderKeepModel` and `ToxicityModel` trained and wired into `ActionScorer`, replacing the Phase 4 heuristic keep-scoring; `NewOrderFillModel` retrained on extended v1.2 features.

**Independent Test**: For each dataset builder, run on a single date and verify: non-empty output, all required columns present, label timestamps strictly after feature timestamps (no future leakage); for models, verify offline AUC/discrimination metrics meet SC-009–SC-011.

### Implementation for User Story 4

- [X] T025 [P] [US4] Implement `RestingOrderKeepModel` class in `models/resting_keep_model.py` per Contract 6 — `__init__(model_path)` loads `.pkl` with joblib, sets `is_loaded`; `predict_batch(states: list[dict])` returns list of `{'keep_fill_prob_5s': float, 'keep_fill_qty_5s': float, 'keep_fill_prob_3s': float, 'keep_fill_qty_3s': float}`; if not loaded: returns zero-filled dicts; feature extraction must select only the columns from `resting_order_keep_value` dataset schema (data-model.md §5b)
- [X] T026 [P] [US4] Implement `ToxicityModel` class in `models/toxicity_model.py` per Contract 7 — `__init__(model_path)` loads `.pkl`; `predict_batch(states: list[dict])` returns list of `{'signed_microprice_drift_5s_bp': float, 'adverse_selection_bp': float}`; zero-filled fallback when not loaded; feature columns from `toxicity_drift_v2` schema (data-model.md §5c)
- [X] T027 [US4] Implement `training/build_new_order_fill_v2.py` — CLI: `--dates`, `--workers`, `--output`; reads `SecurityTick`, `SHStepTrade`/`SZStepTrade`, `SHStepOrder`/`SZStepOrder` from HDB once per symbol/date; for each child order uses `StateBuilder.build()` with v1.2 extended parameters at submission timestamp; labels: `fill_prob_5s`, `fill_ratio_5s`, `fill_qty_5s`, `fill_qty_10s`, `marketable_fill_proxy_1s`, `marketable_fill_proxy_3s` from post-submission `StepTrade`; SZ cancel rows (trade_flag=='4') excluded from trade-flow features; one Parquet per date; schema matches data-model.md §5a
- [X] T028 [P] [US4] Implement `training/build_resting_keep_dataset.py` — CLI: `--dates`, `--workers`, `--output`; for each real child order: sample observation points every 2 seconds from `submit_ts` to `terminal_ts`, plus event-triggered on `is_still_best` state change; at each observation point compute v1.2 state dict + resting-order features using same HDB reads as T027; labels `keep_fill_qty_3s`, `keep_fill_qty_5s`, `keep_fill_prob_3s`, `keep_fill_prob_5s` from StepTrade in [observation_ts, observation_ts + horizon]; no future data in features; schema matches data-model.md §5b
- [X] T029 [P] [US4] Implement `training/build_toxicity_dataset_v2.py` — CLI: `--dates`, `--workers`, `--output`; decision points every 3 seconds within parent order execution windows (matching v1.1 Drift cadence); at each point compute v1.2 state dict using extended StateBuilder; primary label `adverse_selection_bp = ((microprice_5s_future - microprice_now) / microprice_now) * 10000` signed by order side; secondary labels `signed_microprice_drift_5s_bp`, `signed_mid_drift_5s_bp`, `signed_mid_drift_10s_bp`; labels strictly from post-decision data; schema matches data-model.md §5c
- [X] T030 [US4] Implement `training/train_resting_keep_model.py` — CLI: `--dataset-glob`, `--output`; loads all matching Parquet files; date-chronological train/val/test split (no random shuffle); trains XGBoost classifier for `keep_fill_prob_5s` and XGBoost regressor for `keep_fill_qty_5s`; reports AUC and top/bottom quartile discrimination (SC-010); saves combined model object to `models/resting_keep_model_v1.2.pkl` via joblib
- [X] T031 [P] [US4] Implement `training/train_toxicity_model.py` — CLI: `--dataset-glob`, `--output`; same date-split discipline; trains XGBoost regressor for `adverse_selection_bp`; reports top/bottom decile realized drift difference (SC-011); saves to `models/toxicity_model_v1.2.pkl`
- [X] T032 [US4] Update `strategy/action_scorer.py` — add `resting_keep_model` and `toxicity_model` parameters to `__init__`; in `score_and_select_batch()`: call `ToxicityModel.predict_batch()` once per order (state-only); call `RestingOrderKeepModel.predict_batch()` for orders with `active_order_exists=1`; replace Phase 4 heuristic keep-score (T017) with: `keep_score = w_keep * keep_fill_qty_5s / max(child_qty, 1) - w_adverse * adverse_selection_bp / 100`; add `pred_keep_fill` and `pred_toxicity` to every decision log entry
- [X] T033 [US4] Update `twap_strategy.py` adaptive `__init__` — load `RestingOrderKeepModel` from `adap_cfg.get('resting_keep_model_path')` and `ToxicityModel` from `adap_cfg.get('toxicity_model_path')`; pass both to `ActionScorer.__init__`; log load status alongside fill/drift model status
- [X] T034 [US4] Update `config/strategy.yaml` adaptive section with v1.2 model paths and scoring weights — set `fill_model_path: models/fill_model_v1.2.pkl`, `resting_keep_model_path: models/resting_keep_model_v1.2.pkl`, `toxicity_model_path: models/toxicity_model_v1.2.pkl`; set `w_keep: 1.0`, `w_adverse: 0.8`, `churn_penalty: 0.3`, `wait_score: 0.0`, `cancel_cost: 0.1`

**Checkpoint**: Gate D — run offline model evaluation. SC-009 (Fill AUC ≥ 0.81), SC-010 (RestingKeep quartile discrimination), SC-011 (Toxicity decile drift difference) must all pass before proceeding to Phase 7.

---

## Phase 7: User Story 5 — Auditable Decision Logs (Priority: P5)

**Goal**: `validate_decision_log.py` produces a machine-readable safety + behaviour report covering all SC-001–SC-008 invariants. Execution engineers can run a single command to get a PASS/FAIL report per invariant per date.

**Independent Test**: After any backtest run, `python training/validate_decision_log.py --date <DATE> --results-dir results/v1.2` exits 0 on clean run and writes `results/v1.2/safety_report_<date>.json` with fields for each invariant.

### Implementation for User Story 5

- [X] T035 [US5] Extend `training/validate_decision_log.py` with v1.2 behaviour checks — add functions: `check_action_distribution(entries)` (verify no single action type > 90% — SC-007); `check_keep_cancel_rate(entries)` (verify KEEP/CANCEL/REPRICE appear when `active_order_exists=1` — SC-005); `check_reprice_rate_vs_best(entries)` (verify higher reprice/cancel rate when `is_still_best=0` vs `is_still_best=1` — SC-006); `check_event_stream_coverage(entries)` (verify event-stream features populated for ≥ 95% of trading-hours entries — SC-008)
- [X] T036 [US5] Add structured safety report output to `training/validate_decision_log.py` — after all checks, write `results/{version}/safety_report_{date}.json` with fields: `date`, `version`, `total_decisions`, `safety_tier` (dict of SC-001–SC-004 pass/fail + violation count), `behaviour_tier` (dict of SC-005–SC-008 pass/fail + stats), `overall_pass` (bool); script exits with return code 0 if all checks pass, 1 if any safety-tier check fails, 2 if only behaviour-tier fails

**Checkpoint**: All five user stories now implemented. Safety + behaviour log validation is fully automated.

---

## Phase 8: Polish & Cross-Cutting Concerns

**Purpose**: Full integration validation, config archival, and evaluation against all four acceptance tiers.

- [ ] T037 Run full multi-date backtest with all v1.2 components enabled — `python run_backtest.py --workers 4` (check monitor health first per CLAUDE.md rules); run `validate_decision_log.py` for each backtest date; all safety-tier checks must return PASS (Gate A confirmation with full model stack)
- [X] T038 [P] Archive config snapshot — copy `config/strategy.yaml` to `results/v1.2/strategy_v1.2.yaml`; verify file exists and matches the current running config
- [ ] T039 Run `python eval.py` to compute Tier 4 metrics — compare TWAP saving, completion rate distribution, cancel ratio, and child order count vs v1.1 baseline; write aggregated summary to `results/v1.2/eval_summary.yaml` with fields for each SC-012 through SC-015 metric and pass/fail status

**Checkpoint**: All four acceptance tiers complete. Mark version status as `promoted` in `results/v1.2/eval_summary.yaml` if all gates pass, `fail` with failure mode documented if any gate fails.

---

## Dependencies & Execution Order

### Phase Dependencies

- **Phase 1 (Setup)**: No dependencies — start immediately
- **Phase 2 (Foundational)**: Depends on Phase 1 — blocks Gate A validation
- **Phase 3 (US1 — Safety)**: Depends on Phase 2 — **BLOCKS** all other user story phases
- **Phase 4 (US2 — Action Space)**: Depends on Phase 3 Gate A passing
- **Phase 5 (US3 — Event State)**: Depends on Phase 3; independent of Phase 4 (can run in parallel with Phase 4)
- **Phase 6 (US4 — Datasets & Models)**: Depends on Phase 5 (StateBuilder must be extended first); T032–T034 also depend on Phase 4 (ActionScorer base exists)
- **Phase 7 (US5 — Logs)**: Depends on Phase 6 (full log schema established)
- **Phase 8 (Polish)**: Depends on all previous phases

### User Story Dependencies

| Story | Depends On | Can Parallel With |
|-------|-----------|-------------------|
| US1 (P1) — Safety | Foundational (T004, T005) | Nothing |
| US2 (P2) — Action Space | US1 Gate A | US3 (different files) |
| US3 (P3) — Event State | US1 Gate A | US2 (different files) |
| US4 (P4) — Datasets & Models | US3 complete; US2 ActionScorer base | Nothing (sequential) |
| US5 (P5) — Logs | US4 (final log schema) | Nothing |

### Within Each Phase

- T006, T007, T008 (US1): T006 and T007 can run in parallel; T008 depends on neither
- T014, T015 (US2): fully parallel (different parts of same file sections)
- T020, T022 (US3): fully parallel (different files)
- T025, T026 (US4): fully parallel (different files); T028, T029, T031 each parallel
- T027 must precede T030 (fill dataset needed before model training)

### Critical Path

```
T001 → T006+T007 → T009 → T010+T011 → T012 → T013 → [Gate A]
                                                           ↓
                                        T014 → T016 → T017 → T018 → T019 → [Gate C]
                                        T020 → T021 → T023 → T024 → [Gate B]
                                                                        ↓
                                        T027 → T030     T025+T026 → T032 → T033 → T034 → [Gate D]
                                        T028 → T031         ↑
                                        T029 ─────────────────
                                                                        ↓
                                                             T035 → T036 → [US5 done]
                                                                              ↓
                                                             T037 → T038+T039 → [Release]
```

---

## Parallel Execution Examples

### Phase 3 (US1 — Safety): Maximum Parallelism

```
T006: execution/inventory_ledger.py        ─┐
T007: execution/order_state_machine.py     ─┤ All three in parallel
T008: execution/safety_checks.py           ─┘
        ↓ (all complete)
T009: twap_strategy.py __init__ ledger/statemachine setup
T010: twap_strategy.py lifecycle callbacks (fill, cancel, reject)  ─┐ parallel (different methods)
T011: twap_strategy.py state machine calls                          ─┘
        ↓
T012: twap_strategy.py order quantity hard cap
T013: action_scorer.py ledger summary in log
```

### Phase 5 (US3) + Phase 4 (US2) — Fully Parallel

```
Phase 4 worker:                           Phase 5 worker:
T014: ActionType extension               T020: MarketEventBuilder
T015: Action dataclass                   T021: on_t2t_tick handler
T016: generate_unified()                 T022: WorkingOrderBuilder
T017: ActionScorer unified scoring       T023: StateBuilder.build() extension
T018: _execute_action()                  T024: twap_strategy.py state passing
T019: twap_strategy.py dispatch
```

### Phase 6 (US4) — Dataset Builders in Parallel

```
T027: build_new_order_fill_v2.py  ─┐
T028: build_resting_keep_dataset.py─┤ All three dataset builders in parallel
T029: build_toxicity_dataset_v2.py ─┘
        ↓ (datasets complete, model classes T025+T026 also done in parallel)
T030: train_resting_keep_model.py  ─┐ parallel (different datasets)
T031: train_toxicity_model.py      ─┘
        ↓
T032: ActionScorer model wiring
T033: twap_strategy.py model loading
T034: config/strategy.yaml paths
```

---

## Implementation Strategy

### MVP: User Story 1 Only (Phase 1–3)

1. Complete Phase 1: Setup (T001–T003)
2. Complete Phase 2: Foundational (T004–T005)
3. Complete Phase 3: US1 Safety (T006–T013)
4. **STOP AND VALIDATE**: Run `validate_decision_log.py` — must show 0 safety violations
5. **Gate A is the unconditional gate** — no further work is meaningful if this fails

### Incremental Delivery

1. Setup + Foundational → infra ready
2. **US1** → Gate A passes → system is execution-safe ✅
3. **US2 + US3** (parallel) → Gate B + Gate C → system has unified actions + event state ✅
4. **US4** → Gate D → system has trained models, heuristic scoring replaced ✅
5. **US5** → automated log validation in place ✅
6. **Polish** → full multi-date eval, archive, promote ✅

### Parallel Team Strategy

With two developers after Gate A passes:
- **Developer A**: US2 (action space) — T014–T019
- **Developer B**: US3 (event state) — T020–T024

Both work on different files; merge when both gates (B and C) pass, then proceed to US4.

---

## Notes

- `[P]` tasks operate on different files or independent code sections — safe to run concurrently
- Every task includes an exact file path — no ambiguity about where to write code
- Gate A (US1) is the unconditional prerequisite — never skip it in favour of model work
- SZ cancel routing (type==49 trade_flag=='4') applies identically in T020 (online) and T028/T029 (offline builders) — any divergence is a correctness violation per FR-026
- The `on_t2t_tick` callback is the only entry point for t2t events — there is no `on_market_data` callback
- All model files go to `models/` and all training scripts go to `training/` — matches existing project layout
- Commit after each Gate checkpoint to preserve a known-good state
