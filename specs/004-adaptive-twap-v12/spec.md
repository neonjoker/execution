# Feature Specification: Adaptive TWAP v1.2 — Strict Inventory Ledger, Unified Action Space & Event-Aware State

**Feature Branch**: `004-adaptive-twap-v12`
**Created**: 2026-03-25
**Status**: Draft
**Input**: User description: "请基于现有 Adaptive TWAP v1.1 以及 .doc 文件夹中的 adaptive_twap_v1.2_spec.md 文件，设计一版 v1.2 规格：该版本的首要目标是建立严格的执行账本与订单状态机，绝对禁止完成率超过 100%；同时把决策从"新单打分"升级为"统一执行动作选择"，显式覆盖等待、保留已有挂单、撤单、撤单重挂和新发单；状态表达需要从静态盘口 snapshot 升级为融合盘口、成交流、委托流、撤单流以及自身挂单状态的事件感知状态；离线部分需要支持新发单价值、已有挂单保留价值和短时不利选择风险相关的新训练数据集与验收标准。"

---

## Strategy Identity

| Field        | Value                                                                          |
|--------------|--------------------------------------------------------------------------------|
| **Version**  | v1.2                                                                           |
| **Codename** | Ledger                                                                         |
| **Parent**   | Adaptive TWAP v1.1 (`003-adaptive-twap-v1`)                                   |
| **Baseline** | Baseline TWAP v1.0 (`twap_strategy.py`)                                       |
| **Status**   | draft                                                                          |
| **Owner**    | TBD                                                                            |

---

## Problem

Adaptive TWAP v1.1 exposed four critical execution failures:

1. **Overfill bug**: At least one backtest run produced a parent order completion rate of 100.4%, indicating that the system lacks strict quantity conservation. The available-to-send quantity calculation did not account for cancel-pending orders, allowing the system to re-use quantities that were still "in flight".

2. **Narrow action space**: The v1.1 decision loop selects from four candidate new-order actions only (`PASSIVE_IMPROVE`, `PASSIVE_BEST`, `AGGRESSIVE_CROSS`, `AGGRESSIVE_PLUS`). It never formally asks whether an existing resting order should be kept, cancelled, or repriced. This makes the system a "new-order price tweaker" rather than a complete execution controller.

3. **Snapshot-only state**: The decision state is built from the latest order book snapshot (`SecurityTick`). It does not incorporate recent trade flow (`StepTrade`), order flow (`StepOrder`), cancel flow, or the lifecycle of the strategy's own resting orders. Time-sensitive signals — order-flow imbalance, spread deterioration, best-quote flips — are invisible to the model.

4. **Incomplete model targets**: The Fill model predicts whether a new order will fill within 5 seconds. The Drift model predicts 10-second mid-price movement. Neither model can answer: "Is it worth keeping my current resting order?" or "Is the current microstructure environment toxic for passive execution?"

These failures collectively produce a system that is execution-unsafe (overfill) and strategically incomplete (ignores existing working orders, ignores order-flow signals).

---

## Hypothesis

By establishing a strictly audited inventory ledger, expanding the action space to include keep/cancel/reprice decisions, upgrading state representation to incorporate event streams, and adding training datasets that target resting-order value and short-term toxicity, v1.2 will:

1. Eliminate the overfill bug permanently — no parent order will exceed 100.0% completion rate.
2. Produce observable keep/cancel/reprice decisions when resting orders exist, breaking the action concentration pattern seen in v1.1.
3. Improve response quality to microstructure deterioration events (spread widening, best-quote loss, toxic order flow), reducing unnecessary passive waiting.
4. Maintain or improve TWAP saving relative to v1.1 once safety validation is complete.

---

## Template Reference

- **Primary baseline**: Baseline TWAP v1.0 (`twap_strategy.py`) — all TWAP saving figures are expressed relative to VWAP benchmark as defined in `eval.py`.
- **Parent template**: Adaptive TWAP v1.1 (`003-adaptive-twap-v1`) — inherits Fill/Drift model infrastructure, training dataset framework, decision log format, and multi-date runner.
- **Invariant components**: `generate_parent_orders.py`, `eval.py` metric definitions, `monitor/` backend, result directory convention (`results/{version}/`), per-process DB isolation.

---

## Clarifications

### Session 2026-03-25

- Q: How does `on_t2t_tick` distinguish 逐笔委托 from 逐笔成交, and what is the 1-to-1 correspondence between the online callback and offline HDB training data? → A: The `tick_data['type']` field discriminates: `type == 48` (ASCII `'0'`) = 逐笔委托 (StepOrder); `type == 49` (ASCII `'1'`) = 逐笔成交 (StepTrade). The callback for both types is `on_t2t_tick` (not `on_market_data`, which does not exist). Offline HDB tables: `SHStepOrder`/`SZStepOrder` correspond to type==48 events; `SHStepTrade`/`SZStepTrade` correspond to type==49 events. SZ cancel records are a special case: they arrive as type==49 (成交) with `trade_flag == '4'` (ASCII `'4'`), **not** as type==48 委托. The training pipeline must treat SZ type==49 + trade_flag=='4' records as cancel events (not trades) when computing cancel-flow features.

---

## Benchmark Delta

- **Primary metric**: TWAP saving vs VWAP benchmark — target: not worse than v1.1.
- **Safety constraint (ceiling)**: `completion_rate <= 1.000` for 100% of parent orders — this is a hard gate, not a best-effort target.
- **Behaviour constraint (floor)**: keep/cancel/reprice actions must have non-zero frequency when resting orders are active.
- **Secondary constraints**: cancel ratio must not exceed 3× v1.1 baseline; child order count must not increase by more than 50%.
- **Priority**: Safety > Behaviour > Prediction quality > Execution quality. A system that passes safety but fails execution quality is still a valid v1.2 release candidate for further tuning. A system that fails safety is an unconditional FAIL.

---

## User Scenarios & Testing

### User Story 1 — Execution Never Overfills (Priority: P1)

As an execution engineer, I need every parent order to complete at exactly or below its target quantity, regardless of market conditions, concurrent order states, or edge cases in the cancel-confirm cycle.

**Why this priority**: Overfill is a correctness violation and a production red line. All other improvements are meaningless if the system can exceed the authorised quantity.

**Independent Test**: Run a multi-date backtest on the v1.2 strategy. For every parent order in every result file, verify `completion_rate <= 1.000`. This test can be performed before any model changes are introduced — it only requires the ledger and state machine to be in place.

**Acceptance Scenarios**:

1. **Given** a parent order with `target_qty = 10,000` and a resting child order of `qty = 2,000` awaiting cancel confirmation, **When** the strategy slot fires and computes `available_to_send_qty`, **Then** the cancel-pending 2,000 is treated as occupied and `available_to_send_qty` does not include it.

2. **Given** a parent order that has cumulatively filled 9,900 out of 10,000, **When** the strategy attempts to place a new child order of 500, **Then** the child qty is clipped to `min(500, available_to_send_qty) = 100` and the order is placed for 100 only.

3. **Given** any parent order at the end of its execution window, **When** `eval.py` calculates completion rate, **Then** `completion_rate <= 1.000` for 100% of parent orders in the full backtest with zero exceptions.

---

### User Story 2 — Unified Action Selection Covering Resting Orders (Priority: P2)

As a quantitative researcher, I need the system to formally evaluate what to do with a currently resting order — keep it, cancel it, reprice it — and compare those options against waiting or placing a new order, rather than always defaulting to generating new-order candidates.

**Why this priority**: The action space gap is the primary reason v1.1 behaviour concentrates on a single action type. Fixing it directly impacts execution quality and decision explainability.

**Independent Test**: In a backtest where resting orders are active, parse the decision log and confirm non-zero occurrences of `KEEP_EXISTING`, `CANCEL_EXISTING`, and `CANCEL_AND_REPRICE_PASSIVE` actions. This is testable independently of model accuracy using only rule-based scoring.

**Acceptance Scenarios**:

1. **Given** a parent order with one active resting child order and sufficient execution time remaining, **When** the strategy slot fires, **Then** the candidate action set includes at least `KEEP_EXISTING`, `CANCEL_EXISTING`, `CANCEL_AND_REPRICE_PASSIVE`, and `WAIT`.

2. **Given** a resting child order that has fallen behind the best bid by two ticks, **When** the decision model scores candidate actions, **Then** the probability of selecting `CANCEL_AND_REPRICE_PASSIVE` or `CANCEL_EXISTING` is observably higher than when the resting order is still at the best bid.

3. **Given** no active resting orders, **When** the strategy slot fires, **Then** the candidate action set includes `WAIT`, `PLACE_PASSIVE_BEST`, `PLACE_PASSIVE_IMPROVE`, `PLACE_AGGRESSIVE_CROSS` but does not include keep/cancel actions.

---

### User Story 3 — Event-Aware Decision State (Priority: P3)

As an execution engineer, I need the strategy's decision state to incorporate recent trade flow, order flow, cancel flow, and resting order lifecycle, so that the strategy can respond to microstructure deterioration events rather than only reacting to the current order book snapshot.

**Why this priority**: Event-aware state is the prerequisite for meaningful keep/cancel/reprice scoring. Without it, models cannot distinguish toxic flow from benign spread using only snapshot features.

**Independent Test**: Verify that, for a sample of decision log entries after a backtest run, the state fields include populated rolling trade-flow, order-flow, and cancel-flow features alongside order book snapshot features.

**Acceptance Scenarios**:

1. **Given** a decision point occurring within 3 seconds of a large signed trade imbalance event, **When** the strategy computes decision state, **Then** `signed_trade_imbalance_3s` is populated and reflects the recent trade event.

2. **Given** a resting order that lost best-bid status due to a quote change, **When** the strategy computes resting-order features, **Then** `is_still_best = false` and `levels_behind_best >= 1` are reflected in the state before the next decision cycle.

3. **Given** a lunch break (11:30–13:00), **When** the strategy resumes post-lunch, **Then** rolling event-stream features are reset at the break boundary and do not carry pre-lunch data into post-lunch windows.

---

### User Story 4 — New Training Datasets Support Resting-Order Value and Toxicity (Priority: P4)

As a quantitative researcher, I need three new offline training datasets — new-order fill value (v2), resting-order keep value, and short-term toxicity — so that I can train models that answer the full set of execution questions raised by the v1.2 action space.

**Why this priority**: Without new datasets, the extended action space cannot be scored by learned models. Rule-based proxies would be the only fallback, limiting the quality of keep/cancel/reprice decisions.

**Independent Test**: Each dataset builder script can be run independently on a single trading date and produce a non-empty output file with required columns. Labels must use only data after the decision timestamp; this can be verified by comparing feature timestamps against label-computation timestamps in the output.

**Acceptance Scenarios**:

1. **Given** the resting-order keep-value dataset builder is run on one trading date, **When** the output is inspected, **Then** each row corresponds to a real resting child order at a sampled observation time, with `keep_fill_qty_3s` and `keep_fill_qty_5s` labels derived solely from data after the observation timestamp.

2. **Given** the toxicity dataset builder is run on one date, **When** the `adverse_selection_bp` label is computed, **Then** it reflects signed microprice drift over the label horizon using only post-decision data, and the label distribution is not dominated by zero-drift samples.

3. **Given** all three dataset builders are run across the full date range, **When** the output is split into train/validation/test sets, **Then** the split is strictly chronological and no future dates appear in the training partition.

---

### User Story 5 — Auditable Decision Logs (Priority: P5)

As a backtest and evaluation engineer, I need every strategy decision to be logged with the execution ledger summary, the full candidate action set (including blocked actions and their block reasons), model prediction summaries, and the final chosen action and quantity, so that I can diagnose behaviour anomalies and verify safety constraints post-hoc.

**Why this priority**: Explainability is the validation mechanism for all safety and behaviour claims. Without auditable logs, acceptance testing cannot be performed programmatically.

**Independent Test**: After any backtest run, the decision log can be parsed by a validation script that checks all safety invariants without requiring access to market data. The script produces a pass/fail report.

**Acceptance Scenarios**:

1. **Given** a backtest run completes, **When** the decision log is parsed, **Then** every record contains: `parent_order_id`, `decision_ts`, `cum_filled_qty`, `live_working_qty`, `cancel_pending_qty`, `available_to_send_qty`, `candidate_actions`, `blocked_actions`, `block_reasons`, and `chosen_action`.

2. **Given** an action was blocked by the safety filter, **When** the decision log entry is read, **Then** `blocked_actions` lists the action and `block_reasons` provides a human-readable explanation (e.g., "available_to_send_qty < lot_size").

---

### Edge Cases

- **Cancel-confirm delay across slot boundary**: When a cancel request is sent but confirmation arrives in a later slot, the cancel-pending quantity must remain occupied until confirmation. No new orders may use that quantity during the pending window.
- **Available quantity drops to zero mid-execution**: When `available_to_send_qty` reaches zero, only `WAIT` or `KEEP_EXISTING` may be selected. All place actions are suppressed.
- **No valid model score**: When the model fails to score any candidate action (e.g., missing features), the system falls back to `WAIT` and logs the fallback reason.
- **Trading halt or auction phase**: When no valid mid-price exists, all place actions are filtered and only `WAIT` is permitted. Rolling event-stream features are marked as missing for the affected window.
- **Multiple concurrent parent orders on the same symbol**: Each parent order maintains its own independent ledger. Symbol-level market event features are computed once per slot and shared across all parent orders on that symbol.
- **Partial fill on a resting order followed immediately by a cancel**: The partial fill quantity must be booked to `cum_filled_qty` before the cancel confirmation reduces `cancel_pending_qty`. No double-counting or premature release.

---

## Requirements

### Functional Requirements

**Inventory & Safety**

- **FR-001**: The system MUST maintain a per-parent-order execution ledger tracking `target_qty`, `cum_filled_qty`, `live_working_qty`, `cancel_pending_qty`, and `available_to_send_qty` at all times.
- **FR-002**: The system MUST compute `available_to_send_qty = max(0, target_qty − cum_filled_qty − live_working_qty − cancel_pending_qty)` and must not permit any order placement that would result in a negative value.
- **FR-003**: The system MUST treat a cancel-pending order's quantity as occupied until cancel confirmation is received; that quantity MUST NOT be re-released before confirmation.
- **FR-004**: No parent order's `completion_rate` may exceed 100.0% under any market condition. A backtest containing any violation is automatically classified as FAIL.
- **FR-005**: The system MUST perform a second ledger check immediately before submitting any order, catching any ledger changes that occurred between action selection and order submission.
- **FR-006**: The system MUST enforce action priority: Inventory/State Machine > Safety Filter > Action Generator > Model Score. Models may only score actions within the legally permissible set.
- **FR-007**: The system MUST clip any child order quantity to `min(computed_qty, available_to_send_qty)` before placement, and if the result is below `lot_size`, the order MUST NOT be placed.

**Action Space**

- **FR-008**: When no resting order is active, the system MUST offer the following candidate actions: `WAIT`, `PLACE_PASSIVE_BEST`, `PLACE_PASSIVE_IMPROVE`, `PLACE_AGGRESSIVE_CROSS`.
- **FR-009**: When a resting order is active, the system MUST offer the following candidate actions: `WAIT`, `KEEP_EXISTING`, `CANCEL_EXISTING`, `CANCEL_AND_REPRICE_PASSIVE`, `CANCEL_AND_CROSS`.
- **FR-010**: The safety filter MUST suppress any `PLACE_*` action when `available_to_send_qty < lot_size`.
- **FR-011**: The safety filter MUST suppress all actions except `WAIT` when a risk check fails.
- **FR-012**: The safety filter MUST suppress `KEEP_EXISTING` and `CANCEL_*` actions when no resting order is active.
- **FR-013**: The safety filter MUST suppress any `PLACE_*` action when `cancel_pending_qty > 0`, to prevent issuing new orders while a cancel is unconfirmed.

**Event-Aware State**

- **FR-014**: The decision state MUST include rolling features derived from trade flow (volume, count, signed imbalance, average price deviation from mid) over windows of 1s, 3s, 5s, 10s, and 30s. Online source: `on_t2t_tick` events with `type == 49` (逐笔成交). Offline source: `SHStepTrade` / `SZStepTrade` HDB tables. SZ records with `trade_flag == '4'` are cancel records and MUST be excluded from trade-flow features.
- **FR-015**: The decision state MUST include rolling features derived from order flow (add-buy and add-sell volume/count) and cancel flow (cancel-buy and cancel-sell volume/count) over the same windows. Online source for SH: `on_t2t_tick` with `type == 48` (逐笔委托); add orders have `ord_type == 65` (ASCII `'A'`), cancel orders have `ord_type == 68` (ASCII `'D'`). Online source for SZ: add orders arrive as `type == 48`; cancel orders arrive as `type == 49` with `trade_flag == 52` (ASCII `'4'`). Offline source: `SHStepOrder` / `SZStepOrder` HDB tables for add/cancel委托; `SZStepTrade` (trade_flag=='4' rows) for SZ cancels. The computation logic MUST be identical between the offline dataset builder and the online `on_t2t_tick` handler.
- **FR-016**: The decision state MUST include resting-order features when a resting order is active: age since submission, price offset in ticks from current best, whether still at best price, levels behind best, partial fill ratio, time since last fill.
- **FR-017**: Rolling event-stream features MUST be reset at session boundaries (market open, lunch break end) and MUST NOT carry data across those boundaries.
- **FR-018**: All event-stream features MUST use only data available at or before the decision timestamp. No future data may enter the state computation.

**Offline Training Datasets**

- **FR-019**: The system MUST provide a dataset builder for `new_order_fill_v2`, producing one row per real historical child order at its submission timestamp, with state features and fill labels (`fill_prob_5s`, `fill_ratio_5s`, `fill_qty_5s`, `fill_qty_10s`) using only post-submission data for labels.
- **FR-020**: The system MUST provide a dataset builder for `resting_order_keep_value`, producing one row per sampled observation during a real resting order's lifetime, with state and resting-order features and keep-fill labels (`keep_fill_prob_3s`, `keep_fill_qty_3s`, `keep_fill_prob_5s`, `keep_fill_qty_5s`) using only post-observation data for labels.
- **FR-021**: The system MUST provide a dataset builder for `toxicity_drift_v2`, producing decision-point rows with market event features and toxicity labels (`signed_microprice_drift_5s_bp`, `adverse_selection_bp`) derived solely from post-decision data.
- **FR-022**: All three datasets MUST be split strictly by date (train / validation / test). Random shuffling across dates is prohibited.
- **FR-023**: When multiple parent orders share the same symbol on the same date, market data for that symbol MUST be read once and reused across all parent orders for that date.
- **FR-026**: The feature computation logic used in offline dataset builders MUST be functionally identical to the logic used in the online `on_t2t_tick` handler for every event-stream feature. Any exchange-specific branching (e.g., SZ cancel routing) MUST appear in both the offline and online code paths. Discrepancies between offline and online feature values for the same market event are a correctness violation.

**Decision Logging**

- **FR-024**: Every decision cycle MUST write a structured log entry containing: `parent_order_id`, `decision_ts`, ledger summary (all five ledger fields), `candidate_actions`, `blocked_actions`, `block_reasons`, model prediction summaries, `chosen_action`, `chosen_qty`.
- **FR-025**: The decision log MUST be parseable by a standalone validation script that checks safety invariants without requiring access to market data.

### Key Entities

- **Execution Ledger**: Per-parent-order accounting record tracking target, filled, working, cancel-pending, and available quantities. Updated on every order lifecycle event. The single authoritative source for "how much can be sent".
- **Order State Machine**: Per-child-order state record governing legal state transitions (submitted → working → cancel-pending → terminal). Prevents duplicate terminal states and premature quantity release.
- **Market Event Cache**: Per-symbol, per-date precomputed rolling features derived from tick, trade, and order streams. Shared across all parent orders on the same symbol/date to avoid redundant data reads.
- **Resting Order Feature Set**: Per-active-child-order snapshot of resting order lifecycle attributes (age, price position, fill progress), computed at each decision point where a resting order is active.
- **Candidate Action**: A fully specified execution intent (action type + optional price offset + optional quantity), classified as either legal (passed safety filter) or blocked (with reason recorded).
- **Training Dataset (v2)**: One of the three offline datasets (`new_order_fill_v2`, `resting_order_keep_value`, `toxicity_drift_v2`), each with strictly future-safe labels and date-based train/val/test splits.

---

## Success Criteria

### Tier 1 — Safety (Gate: must pass before Tier 2 evaluation)

- **SC-001**: 100% of parent orders in the full multi-date backtest have `completion_rate <= 1.000`. Zero exceptions permitted.
- **SC-002**: No negative ledger field (`remaining_qty`, `live_working_qty`, `cancel_pending_qty`, `available_to_send_qty`) appears in any decision log entry across the backtest.
- **SC-003**: No child order enters a terminal state more than once. Zero duplicate-terminal events in any backtest run.
- **SC-004**: No cancel-pending quantity is re-released before cancel confirmation arrives. Zero premature releases in any decision log.

### Tier 2 — Behaviour (Gate: must pass before Tier 3 evaluation)

- **SC-005**: In backtests where resting orders are active, `KEEP_EXISTING`, `CANCEL_EXISTING`, and `CANCEL_AND_REPRICE_PASSIVE` each appear in the decision log with non-zero frequency (> 0% of decision cycles where a resting order is active).
- **SC-006**: When `is_still_best = false` for a resting order, the rate of `CANCEL_EXISTING` or `CANCEL_AND_REPRICE_PASSIVE` selections is measurably higher than when `is_still_best = true`.
- **SC-007**: The action distribution across all decision cycles shows no single action type accounting for more than 90% of choices. (v1.1 showed >90% concentration on `PASSIVE_IMPROVE`; this must be broken.)
- **SC-008**: Decision log entries include populated event-stream features (non-null rolling trade/order/cancel features) for at least 95% of decision points during continuous trading hours.

### Tier 3 — Model Prediction Quality

- **SC-009**: The `new_order_fill_v2` model achieves AUC >= 0.81 on the held-out test set (matching or exceeding v1.1 Fill model AUC of 0.8148).
- **SC-010**: The `resting_order_keep_value` model shows statistically distinguishable `keep_fill_prob_5s` distributions between the top and bottom quartile of samples ranked by realized keep-fill outcome.
- **SC-011**: The `toxicity_drift_v2` model shows a meaningful difference in realized microprice drift between the top and bottom decile of predicted `adverse_selection_bp` scores on the test set.

### Tier 4 — Execution Quality (evaluated only after Tiers 1–3 pass)

- **SC-012**: Average TWAP saving across the backtest period is not worse than v1.1 (no regression beyond sampling noise).
- **SC-013**: The fraction of parent orders requiring aggressive tail-end catching does not increase relative to v1.1.
- **SC-014**: The average cancel-to-new-order ratio does not exceed 3× the v1.1 baseline.
- **SC-015**: Total child order count does not increase by more than 50% relative to v1.1 for equivalent parent order sets.

---

## Change Surface

**New modules — execution safety**
- `execution/inventory_ledger.py` — Execution ledger and accounting
- `execution/order_state_machine.py` — Child order state transitions
- `execution/safety_checks.py` — Pre-action and pre-submission safety filters

**New modules — features**
- `features/market_event_builder.py` — Rolling trade/order/cancel flow features
- `features/working_order_builder.py` — Resting order state features
- `features/regime_builder.py` — Liquidity/volatility/time-of-day regime labels

**New modules — datasets**
- `training/build_new_order_fill_v2.py`
- `training/build_resting_keep_dataset.py`
- `training/build_toxicity_dataset_v2.py`

**New modules — models**
- `models/resting_keep_model.py`
- `models/toxicity_model.py`

**Modified — strategy**
- `strategy/action_scorer.py` — Extended to score keep/cancel/reprice actions using new models
- `twap_strategy.py` — Integrates ledger, event-aware state, unified action space

**Modified — config**
- `config/strategy.yaml` — Version bumped to v1.2; new adaptive parameters added

**Invariant — not changed**
- `generate_parent_orders.py`
- `eval.py` (metric definitions unchanged)
- `monitor/` (monitoring backend)
- `run_backtest.py` (no structural changes expected)
- Result directory convention (`results/{version}/`)

---

## Environment & Dependencies

- **Virtual environment**: `../optimal_execution/.venv/` (activation: `D:/GTHT/optimal_execution/.venv/Scripts/activate`). No alternative environment permitted.
- **Existing dependencies**: XGBoost, pandas, numpy, joblib, PyYAML — already present in venv.
- **HDB access**: Required for dataset construction (`hdb` module available via venv). Dataset builders follow the same HDB access pattern as v1.1.
- **No new external dependencies** are introduced by this spec.

---

## Experiment Plan

**Phase 1 — Safety Validation** (no model changes required)
1. Integrate `InventoryLedger`, `OrderStateMachine`, `SafetyChecks` into `twap_strategy.py`.
2. Run backtest with same dates and parent orders as v1.1 evaluation, version set to v1.2.
3. Run `training/validate_decision_log.py` to check SC-001 through SC-004.
4. Run `eval.py` and confirm no overfill.

**Phase 2 — Dataset Construction**
1. Build market event cache for each trading date.
2. Run all three dataset builders across the full date range with `--workers 4`.
3. Verify each output: non-empty, correct columns, no future leakage, chronological splits.

**Phase 3 — Model Training**
1. Train `RestingOrderKeepModel` on `resting_order_keep_value` dataset.
2. Train `ToxicityModel` on `toxicity_drift_v2` dataset.
3. Retrain `NewOrderFillModel` on `new_order_fill_v2` dataset with event-stream features.
4. Evaluate each model offline against SC-009, SC-010, SC-011.

**Phase 4 — Full Integration Backtest**
1. Enable v1.2 adaptive mode: `adaptive.enabled: true`, `version: v1.2` in `config/strategy.yaml`.
2. Run full multi-date backtest (with monitoring if server is running):
   ```
   python run_backtest.py --workers 4
   ```
3. Evaluate against all four tiers in order.

**Backtest scope**: Same date range as v1.1 evaluation. Results stored in `results/v1.2/`.

---

## Performance Feedback Plan

- **Primary metric**: TWAP saving vs VWAP benchmark (definition from `eval.py`).
- **Comparison**: v1.2 vs v1.1 vs baseline v1.0.
- **Secondary metrics**: completion rate distribution, cancel ratio, tail-aggressiveness rate, child order count, action distribution from decision logs.
- **Safety report**: `training/validate_decision_log.py` produces a per-run safety report covering SC-001 through SC-004.
- **Storage**: `results/v1.2/results_{date}.yaml` per date; aggregated evaluation in `results/v1.2/eval_summary.yaml`.

---

## Acceptance Criteria

Ordered by priority; each tier gates the next:

1. **Safety gate**: SC-001, SC-002, SC-003, SC-004 — all must pass with zero violations. Any violation is an unconditional FAIL.
2. **Behaviour gate**: SC-005, SC-006, SC-007, SC-008 — all must pass. Passing safety but showing no keep/cancel/reprice decisions is an incomplete release.
3. **Prediction gate**: SC-009, SC-010, SC-011 — model performance thresholds must be met.
4. **Quality gate**: SC-012, SC-013, SC-014, SC-015 — no regression in execution quality metrics.

A v1.2 release is valid only when all four gates pass in sequence.

---

## Archival Plan

- **Config snapshot**: `results/v1.2/strategy_v1.2.yaml` — copy of `config/strategy.yaml` at the time of the final validation run.
- **Result files**: `results/v1.2/results_{date}.yaml` — one per backtest date, never overwritten.
- **Evaluation summary**: `results/v1.2/eval_summary.yaml` — aggregated metrics across all dates.
- **Model artifacts**: `models/fill_model_v1.2.pkl`, `models/resting_keep_model_v1.2.pkl`, `models/toxicity_model_v1.2.pkl`.
- **Dataset registry**: Record of builder commands, date ranges, and output Parquet paths used for training.
- **Status outcome**: One of `draft` / `testing` / `fail` / `promoted`. If `fail`, the failure mode is documented. If `promoted`, the promotion date and reviewer are recorded.
- **Superseded version**: v1.1 (`003-adaptive-twap-v1`) — remains archived, results not deleted.

---

## Assumptions

1. The HDB data access pattern established in v1.1 (symbol-level batch read, reuse across parent orders on the same date) is preserved and extended in v1.2 builders.
2. The `resting_order_keep_value` model is trained as a separate model in v1.2. If training data proves insufficient, a rule-based proxy is acceptable for a v1.2-beta iteration with explicit documentation.
3. The `cancel_reprice_value` dataset (Dataset C in the design guide) is deferred to v1.3. In v1.2, cancel-vs-keep trade-offs are approximated by combining `RestingOrderKeepModel` + `NewOrderFillModel` + `ToxicityModel` scores.
4. Decision points follow the existing 3-second interval rhythm inherited from v1.1, with additional event-triggered points on best-quote change and `is_still_best` transitions. A fully event-driven architecture is deferred.
5. Version naming follows internal engineering convention: `v1.2` (not `v2`).
