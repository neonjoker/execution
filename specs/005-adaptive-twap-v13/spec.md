# Feature Specification: Adaptive TWAP v1.3 — Completion Repair, Triggered Reprice/Cross & Institution Policy Distillation

**Feature Branch**: `005-adaptive-twap-v13`
**Created**: 2026-03-28
**Status**: Draft
**Input**: User description: "Please create a detailed implementation-oriented spec for Adaptive TWAP v1.3 based on @.doc\adaptive_twap_v1.3_spec_design.md. The spec must preserve ledger/safety guardrails, add completion repair mode, activate CANCEL_AND_REPRICE_PASSIVE and CANCEL_AND_CROSS under stale/high-pressure scenarios, introduce institution policy distillation using real institution child-order data, clearly define data sources and label generation logic for all new datasets, and include concrete module changes, online scoring updates, logging/observability requirements, expected improvements, and strict acceptance criteria."

---

## Strategy Identity

| Field | Value |
|-------|-------|
| **Version** | v1.3 |
| **Codename** | Repair |
| **Parent** | Adaptive TWAP v1.2 (`004-adaptive-twap-v12`) |
| **Baseline** | Baseline TWAP v1.0 (`adaptive.enabled: false`) |
| **Status** | draft |
| **Primary Goal** | Recover completion while preserving v1.2 timing alpha and hard safety invariants |

---

## Problem

Adaptive TWAP v1.2 solved the most dangerous correctness issue by introducing the ledger, order state machine, unified action space, and safety checks. It also demonstrated that timing-driven concentration can produce real price improvement versus the baseline on fully completed shared orders.

However, v1.2 still exhibits five production-blocking weaknesses:

1. **Completion regression**: full completion rate dropped relative to earlier versions, especially in lagging and tail-window orders.
2. **Action under-activation**: `WAIT` and `KEEP_EXISTING` dominate decision logs, while `CANCEL_AND_REPRICE_PASSIVE`, `CANCEL_AND_CROSS`, and even aggressive place actions rarely win.
3. **No explicit completion repair mode**: the strategy knows local fill/cost/toxicity trade-offs but lacks a separate execution mode that deliberately repairs schedule lag when remaining time collapses.
4. **No institution action prior**: the system predicts market outcomes, but not what skilled institutional execution would choose in the same state.
5. **Decision-log observability gap**: v1.2 logs are insufficiently complete for diagnosing why stale orders were kept, why aggressive escalation did not happen, or how close blocked actions were to activation.

These weaknesses make v1.2 safe but too conservative. The next version must preserve v1.2 safety while becoming materially more decisive under stale-order and high-pressure conditions.

---

## Hypothesis

If v1.3 adds an explicit completion-repair mode, trigger-based reprice/cross escalation, and institution-policy distillation on top of the existing v1.2 ledger and unified action framework, then the system will:

1. Increase full completion rate and reduce incomplete-order shortfall without permitting overfill.
2. Produce observable, non-trivial usage of `CANCEL_AND_REPRICE_PASSIVE` and `CANCEL_AND_CROSS` in states where passive waiting has low expected value.
3. Preserve most of the timing alpha demonstrated by v1.2 by remaining selective in normal conditions and escalating only when pressure or staleness justifies it.
4. Improve post-trade diagnosability by logging execution mode, trigger activation, priors, blocked reasons, and component scores for every decision.

---

## Clarifications

### Session 2026-03-28

- Q: 后续任意脚本是否需要显式控制内存占用以避免机器级崩溃？ -> A: 是，默认采用分块/流式处理并禁止整日全量常驻内存。

---

## Template Reference

- **Primary baseline**: Baseline TWAP v1.0 semantics remain unchanged when `adaptive.enabled: false`.
- **Parent template**: v1.2 (`004-adaptive-twap-v12`) provides the authoritative ledger, state machine, unified action space, decision-log validator, and safety-report conventions.
- **Invariant components**: `generate_parent_orders.py`, `eval.py` benchmark definitions, results versioning under `results/{version}/`, and monitor integration conventions remain unchanged.
- **Data dependency chain**: `parent_orders -> backtest -> child_orders -> datasets -> models -> execution` remains mandatory.

---

## Benchmark Delta

- **Primary metric**: completion improvement versus v1.2, measured by full-completion rate and incomplete-order shortfall.
- **Safety gate**: zero parent orders with `completion_rate > 1.000`; zero ledger invariant violations.
- **Behaviour gate**: reprice/cross actions must have non-zero chosen frequency in the stale/high-pressure subsets where they are expected to activate.
- **Price-preservation gate**: timing alpha on fully completed shared orders must not collapse into baseline-like uniform execution.
- **Observability gate**: every decision must explain mode, trigger state, priors, blocked actions, and final scoring decomposition.
- **Priority order**: Safety > Completion > Behaviour > Price preservation > Convenience.

---

## User Scenarios & Testing

### User Story 1 — Repair Lagging Orders Without Breaking Safety (Priority: P1)

As an execution engineer, I need lagging parent orders to enter a stricter completion-repair regime that can reprice, cross, and upsize child orders when needed, while still guaranteeing that no parent order exceeds its target quantity.

**Why this priority**: Completion repair is the core v1.3 objective, but it is only valid if the v1.2 safety guarantees remain absolute.

**Independent Test**: Run a v1.3 backtest over the standard evaluation dates and confirm that lagging orders show repair-mode activation while all safety invariants still pass in the decision-log validator.

**Acceptance Scenarios**:

1. **Given** a parent order whose `schedule_gap_ratio` exceeds the repair threshold and whose `remaining_trading_sec` is shrinking, **When** the strategy evaluates the next slot, **Then** it enters `COMPLETION_REPAIR` mode and suppresses passive waiting bias in favour of stronger execution actions.
2. **Given** a lagging parent order with only 300 shares available to send after ledger accounting, **When** repair mode proposes a larger child quantity, **Then** the final submitted quantity is clipped to `available_to_send_qty` and never exceeds the remaining safe inventory.
3. **Given** any v1.3 backtest result, **When** `training/validate_decision_log.py` evaluates the run, **Then** there are zero overfill, negative-inventory, or premature quantity-release violations.

---

### User Story 2 — Reprice and Cross Stale Working Orders (Priority: P2)

As a quantitative researcher, I need stale or low-value resting orders to be actively repriced or crossed when the expected value of keeping them deteriorates, so the action space is genuinely exercised instead of staying dominated by `KEEP_EXISTING`.

**Why this priority**: v1.2 already has the action vocabulary; v1.3 must make the dormant actions operational in the right states.

**Independent Test**: Filter decision logs to resting-order states that are stale or high-pressure and verify non-zero chosen counts for both `CANCEL_AND_REPRICE_PASSIVE` and `CANCEL_AND_CROSS`.

**Acceptance Scenarios**:

1. **Given** a resting order that is no longer at the best quote and has low `keep_fill_prob_3s`, **When** `reprice_trigger_flag` evaluates true, **Then** `CANCEL_AND_REPRICE_PASSIVE` receives a positive trigger bonus and can win the action selection.
2. **Given** a parent order in repair mode with a stale resting order and high required completion rate, **When** `cross_trigger_flag` evaluates true, **Then** `CANCEL_AND_CROSS` becomes a legal candidate with a higher score than passive keep/wait choices unless blocked by safety.
3. **Given** a resting order that remains at best and still has acceptable near-term keep value, **When** the strategy scores actions, **Then** `KEEP_EXISTING` may still win and the triggers remain inactive.

---

### User Story 3 — Learn Institution Action Priors From Real Child Orders (Priority: P3)

As a strategy researcher, I need the system to learn from real institution child-order behaviour so that online decisions can incorporate a prior for action type and order intensity under states similar to those seen in production institution execution.

**Why this priority**: market-outcome models alone do not answer "what would a skilled institution do now?" Policy distillation adds that missing behavioural prior.

**Independent Test**: Build the institution action dataset for one date range, train the prior model, and verify that online scoring logs non-empty institution action probabilities and size priors during backtests.

**Acceptance Scenarios**:

1. **Given** a real institution order lifecycle showing cancel-then-reprice to a better passive level, **When** the dataset builder maps the event sequence, **Then** the sample label becomes `CANCEL_AND_REPRICE_PASSIVE`.
2. **Given** a fixed-interval decision timestamp during an institution parent order with no new action and an active working child order, **When** the dataset builder samples the point, **Then** the label becomes `KEEP_EXISTING`.
3. **Given** a trained institution prior model, **When** the online scorer evaluates a high-pressure state, **Then** the decision log records action priors for all supported actions and the size prior used in quantity selection.

---

### User Story 4 — Diagnose Why Escalation Did or Did Not Happen (Priority: P4)

As a backtest engineer, I need decision logs and analysis reports that explain why repair mode, reprice triggers, cross triggers, and institution priors did or did not influence a choice, so debugging does not require reconstructing the entire decision path from raw state alone.

**Why this priority**: v1.3 adds more moving parts than v1.2; without stronger observability, failures will be expensive to diagnose.

**Independent Test**: Parse one backtest day of decision logs and generate the trigger-activation, incomplete-order, and prior-alignment analysis outputs without manual log repair.

**Acceptance Scenarios**:

1. **Given** a stale-order decision point, **When** the decision record is read, **Then** it includes execution mode, trigger flags, trigger reasons, component score contributions, blocked-action reasons, and chosen quantity.
2. **Given** a malformed or partial decision-log write attempt, **When** the log writer flushes the record, **Then** the final JSONL remains line-complete and parseable by validation scripts.
3. **Given** a backtest with incomplete orders, **When** the incomplete-order analysis script runs, **Then** it identifies the first lag point, stale-order segments, and repair opportunities per incomplete parent order.

---

### Edge Cases

- **Cancel pending plus repair mode**: repair mode may not bypass the rule that cancel-pending quantity remains occupied until confirmation.
- **Stale but inventory-exhausted**: if an order is stale but `available_to_send_qty < lot_size`, place and cancel-and-replace actions must remain blocked even in repair mode.
- **Institution data missing lifecycle end states**: dataset generation must drop or explicitly mark unresolvable samples rather than infer unsupported labels.
- **Lunch break boundary**: all rolling windows and stale timers must reset at the session break; triggers cannot use pre-lunch activity after the afternoon reopen.
- **High pressure with empty book depth**: when crossing is indicated but there is insufficient valid quote information, the cross trigger may activate but the action must be blocked with a recorded reason.
- **Baseline isolation**: if `adaptive.enabled: false`, no completion-repair features, institution priors, or trigger logic may affect the baseline path.

---

## Requirements

### Functional Requirements

**Safety Preservation**

- **FR-001**: v1.3 MUST reuse the v1.2 ledger, state machine, and safety checks as the authoritative safety layer for all action selection and order submission.
- **FR-002**: The system MUST continue to compute `available_to_send_qty = max(0, target_qty - cum_filled_qty - live_working_qty - cancel_pending_qty)` and MUST reject or clip any action that would violate this bound.
- **FR-003**: No v1.3 feature, including repair mode, institution size priors, or cross escalation, may override ledger clipping, lot-size checks, or cancel-pending occupancy rules.
- **FR-004**: The baseline TWAP path (`adaptive.enabled: false`) MUST remain free of adaptive feature builders, trigger logic, institution priors, and repair-mode side effects.

**Execution Mode**

- **FR-005**: The strategy MUST classify each adaptive decision point into one of two execution modes: `ALPHA_CAPTURE` or `COMPLETION_REPAIR`.
- **FR-006**: `COMPLETION_REPAIR` mode MUST activate when lag- and urgency-related state indicates that the parent order is materially behind schedule or approaching tail-risk for incomplete execution.
- **FR-007**: The decision record MUST store both `execution_mode` and a machine-readable `repair_mode_reason`.
- **FR-008**: In `COMPLETION_REPAIR`, the scorer MUST penalize `WAIT` and `KEEP_EXISTING` relative to v1.2 and increase the relative attractiveness of passive-improve, reprice, and cross actions.

**Trigger-Based Action Activation**

- **FR-009**: The system MUST compute `reprice_trigger_flag`, `reprice_trigger_reason`, and `reprice_trigger_strength` for states with an active resting order.
- **FR-010**: The system MUST compute `cross_trigger_flag`, `cross_trigger_reason`, and `cross_trigger_strength` for states where aggressive escalation may be warranted.
- **FR-011**: `CANCEL_AND_REPRICE_PASSIVE` MUST be a score-competitive candidate in stale-order states where keep-value is low and repricing is legal.
- **FR-012**: `CANCEL_AND_CROSS` MUST be a score-competitive candidate in stale/high-pressure states where repair urgency and cross-trigger strength justify aggressive escalation.
- **FR-013**: Blocked reprice or cross actions MUST remain visible in the decision log with explicit block reasons even when not legally executable.

**Institution Policy Distillation**

- **FR-014**: The system MUST provide an institution action dataset built from real institution child-order lifecycle data rather than synthetic or self-generated child orders.
- **FR-015**: Institution samples MUST be expressed in the same action space used online: `WAIT`, `PLACE_PASSIVE_BEST`, `PLACE_PASSIVE_IMPROVE`, `PLACE_AGGRESSIVE_CROSS`, `KEEP_EXISTING`, `CANCEL_EXISTING`, `CANCEL_AND_REPRICE_PASSIVE`, `CANCEL_AND_CROSS`.
- **FR-016**: The institution dataset MUST contain both action-type labels and order-intensity labels aligned to the institution parent-order state at each sampled decision time.
- **FR-017**: Online scoring MUST consume institution policy outputs as priors or bonuses and MUST NOT use them to bypass safety filters or directly force an action.

**State & Feature Expansion**

- **FR-018**: The decision state MUST add completion-pressure features including time ratio, completion ratio, schedule gap, remaining quantity, required completion rate, recent fill progress, and tail-window flags.
- **FR-019**: The decision state MUST add resting-order staleness features including active-order age, price offset to best, queue-loss proxy, time since last fill, and stale-score signals.
- **FR-020**: Offline and online feature computation for trade flow, order flow, cancel flow, completion pressure, and stale-order state MUST be functionally aligned and future-safe.
- **FR-021**: Symbol-level market/event caches MUST be reusable across multiple parent orders and institution samples on the same symbol/date.

**New and Updated Datasets**

- **FR-022**: The system MUST produce `new_order_fill_v3`, `resting_keep_v3`, `toxicity_v3`, `institution_action_distill`, and `completion_regression_analysis` datasets with documented columns, label horizons, and provenance.
- **FR-023**: All training datasets that depend on strategy child orders MUST be generated only from backtest-produced `child_orders`, never directly from raw market data.
- **FR-024**: Label generation for all new datasets MUST use only information strictly after the decision or submission timestamp and MUST preserve chronological train/validation/test boundaries.
- **FR-025**: The completion-regression analysis dataset MUST be diagnostic-only and MUST NOT be silently mixed into supervised training pipelines.

**Logging & Observability**

- **FR-026**: Every adaptive decision cycle MUST log execution mode, trigger states, institution priors, component score contributions, blocked-action reasons, and final chosen quantity in a parseable JSONL record.
- **FR-027**: Decision-log writes MUST be line-complete and resilient against truncation under the repository’s multi-process or multi-threaded execution patterns.
- **FR-028**: The validation and analysis toolchain MUST be extended to report repair activation, trigger activation, incomplete-order diagnostics, institution-prior alignment, and all v1.2 safety invariants.

**Performance & Resource Safety**

- **FR-029**: All new or modified offline scripts in v1.3 MUST use bounded-memory processing, including symbol/date chunking, incremental parquet writes, and prompt release of intermediate buffers.
- **FR-030**: No v1.3 dataset builder, trainer, or analysis script may require keeping a full-day multi-symbol event table or full output row set resident in memory when an equivalent chunked or streaming implementation is practical.

### Key Entities

- **Execution Mode**: Decision-time classification describing whether the order is optimising for timing alpha (`ALPHA_CAPTURE`) or actively repairing lag (`COMPLETION_REPAIR`).
- **Repair Trigger State**: Structured record containing reprice/cross trigger flags, reasons, strengths, and block reasons for stale or urgent orders.
- **Institution Decision Sample**: One timestamped institution-policy training example containing market state, parent progress, working-order context, action label, and size/intensity label.
- **Institution Prior Output**: Online inference object containing per-action probabilities or scores plus a bounded size prior used by the action scorer and quantity logic.
- **Completion Regression Record**: Diagnostic record for an incomplete v1.2 order, including lag onset, stale segments, missed escalation windows, and theoretical repair opportunities.
- **Extended Decision Log Record**: Auditable decision snapshot containing ledger state, candidate actions, score decomposition, triggers, priors, blocked reasons, and chosen action/qty.

---

## Data Sources & Label Definitions

### Source A — Market Microstructure Data

- `SecurityTick` provides order-book state, best prices, depth, spread, and microprice inputs.
- `SHStepTrade` / `SZStepTrade` provide recent trade flow, signed trade imbalance, and short-horizon drift labels.
- `SHStepOrder` / `SZStepOrder` provide add-order and cancel-order flow features and passive-queue-change signals.
- All HDB access MUST follow the repository’s approved `DB(...).open_file(...).open_read_task(...).read()` pattern and the time axis MUST be converted explicitly from `hhmmssmmm`.

### Source B — Strategy-Generated Lifecycle Data

- `config/parent_orders_{date}.yaml` provides execution intent, timing window, target quantity, and benchmark linkage.
- `results/{version}/child_orders_{date}.parquet` provides real strategy child-order submission, fill, and terminal-state outcomes.
- `results/{version}/decision_log_{date}.jsonl` provides sampled decision states, legal/blocked actions, and chosen behaviour for self-generated datasets and validation.
- `training/validate_decision_log.py` and safety reports provide invariant diagnostics.

### Source C — Real Institution Child-Order Data

Required fields for institution-policy distillation:

- institution parent identifier or stable execution task identifier
- symbol and side
- child-order submit time
- child-order price and size
- child-order state changes including fill, cancel, replace, and terminal state
- enough lifecycle linkage to reconstruct whether a cancel was followed by reprice, cross, or inaction

If lifecycle linkage is incomplete, the sample must be dropped or marked unusable. No unsupported label inference is allowed.

### Dataset A — `new_order_fill_v3`

**Purpose**: score prospective new-order actions in the v1.3 action space.

**Sample unit**: one row per real submitted child order from strategy backtests.

**Primary key**:
- `trade_date`
- `symbol`
- `parent_order_id`
- `child_order_id`
- `submit_ts`

**Feature groups**:
- market state at `submit_ts`
- completion-pressure state
- ledger state
- action attributes: action type, price offset, side, quantity, passive/aggressive indicator

**Labels**:
- `fill_qty_5s`: filled quantity in `(submit_ts, submit_ts + 5s]`, capped by submitted quantity
- `fill_prob_5s`: `1` if `fill_qty_5s > 0`, else `0`
- `fill_ratio_5s`: `fill_qty_5s / order_qty`
- `fill_qty_10s`: filled quantity in `(submit_ts, submit_ts + 10s]`, capped by submitted quantity

**Label rule**: use only post-submission fills and market outcomes; no future leakage into features.

### Dataset B — `resting_keep_v3`

**Purpose**: estimate the value of keeping an existing order rather than replacing or cancelling it.

**Sample unit**: one row per sampled observation time during the lifetime of a real active child order.

**Sampling**:
- fixed interval sampling every 1-2 seconds
- event-driven samples when the order loses best, exceeds stale-age thresholds, receives a fill, or repair pressure increases materially

**Primary key**:
- `trade_date`
- `symbol`
- `parent_order_id`
- `child_order_id`
- `observe_ts`

**Feature groups**:
- market state at `observe_ts`
- active-order state and staleness features
- completion-pressure and ledger features

**Labels**:
- `keep_fill_qty_3s`
- `keep_fill_prob_3s`
- `keep_fill_qty_5s`
- `keep_fill_prob_5s`

Where each keep label measures fills that would actually arrive on the currently working order within the forward horizon after `observe_ts`.

### Dataset C — `toxicity_v3`

**Purpose**: estimate short-horizon adverse selection and guide repair-mode choice between passive reprice and aggressive cross.

**Sample unit**: one row per strategy decision point.

**Sampling**:
- every 3 seconds during active execution
- additional forced samples on spread regime change, best-quote flip, stale-order onset, repair-threshold crossing, or other deterioration events

**Labels**:
- `signed_microprice_drift_5s_bp`
- `signed_mid_drift_5s_bp`
- `signed_mid_drift_10s_bp`
- `adverse_selection_bp`

**Label rule**: drifts are measured strictly after the decision timestamp and signed relative to parent-order side.

### Dataset D — `institution_action_distill`

**Purpose**: learn institution action-type and quantity-intensity priors from real institution behaviour.

**Sample unit**: one institution decision point.

**Sampling modes**:
- event samples at actual institution actions
- blank decision samples at fixed intervals during the parent-order life when no action occurs

**Primary key**:
- `trade_date`
- `symbol`
- `institution_parent_id`
- `decision_ts`

**Feature groups**:
- same market, pressure, regime, and working-order state used online by the strategy
- institution-progress augmentations such as fills so far, child count so far, recent cancel count, and remaining parent quantity

**Action labels**:
- `WAIT`
- `PLACE_PASSIVE_BEST`
- `PLACE_PASSIVE_IMPROVE`
- `PLACE_AGGRESSIVE_CROSS`
- `KEEP_EXISTING`
- `CANCEL_EXISTING`
- `CANCEL_AND_REPRICE_PASSIVE`
- `CANCEL_AND_CROSS`

**Action mapping rules**:
- cancel followed shortly by better passive replacement -> `CANCEL_AND_REPRICE_PASSIVE`
- cancel followed shortly by aggressive crossing order -> `CANCEL_AND_CROSS`
- no new action with active working order -> `KEEP_EXISTING`
- no new action and no working order -> `WAIT`

**Intensity labels**:
- raw `inst_child_qty`
- `inst_child_qty / remaining_qty`
- `inst_child_qty / opp_depth1`
- `inst_child_qty / recent_trade_10s`

### Dataset E — `completion_regression_analysis`

**Purpose**: diagnose why v1.2 left orders incomplete and identify where v1.3 repair rules should activate.

**Sample unit**: one reconstructed decision record for a v1.2 incomplete parent order.

**Outputs**:
- lag-onset timestamp
- stale-order segments
- windows where reprice or cross likely should have activated
- estimated repair opportunities by mode and trigger class

**Usage rule**: this dataset is diagnostic and threshold-tuning only; it is not a supervised training source.

---

## Change Surface

**New modules — strategy**
- `strategy/execution_mode.py` — repair-mode classifier/rules
- `strategy/reprice_trigger.py` — stale-order and keep-value repricing trigger
- `strategy/cross_trigger.py` — urgency/toxicity-based aggressive escalation trigger

**Modified modules — strategy**
- `strategy/action_scorer.py` — adds mode bonus, trigger bonus, institution prior bonus, and extra penalties
- `strategy/action_generator.py` or unified-action generator — ensures dormant actions are represented consistently in candidate sets
- `twap_strategy.py` — integrates repair mode, trigger evaluation, institution priors, quantity adaptation, and extended logging

**Modified modules — features**
- `features/state_builder.py` — adds completion-pressure and stale-order feature groups
- `features/market_event_builder.py` — extended shared event cache and aligned online/offline feature logic
- `features/working_order_builder.py` — expands active-order staleness and queue-loss signals
- `features/regime_builder.py` — adds regimes needed for repair thresholds and institution priors

**New modules — models**
- `models/institution_policy_prior.py` — loads and serves institution action and size priors

**Modified modules — models**
- existing fill/keep/toxicity wrappers may require v1.3-compatible feature schemas and scoring outputs

**New modules — training**
- `training/build_institution_action_dataset.py`
- `training/train_institution_policy_model.py`
- `training/analyze_incomplete_orders.py`
- `training/analyze_stale_orders.py`
- `training/analyze_trigger_activation.py`
- `training/analyze_institution_prior_alignment.py`

**Modified modules — training**
- `training/build_new_order_fill_v2.py` -> either evolve to v3 semantics or add a new v3 builder
- `training/build_resting_keep_dataset.py` -> extend to v3 sampling and labels
- `training/build_toxicity_dataset_v2.py` -> extend to v3 event-triggered sampling and labels
- `training/validate_decision_log.py` — add repair/trigger/prior completeness and new safety assertions

**Modified modules — config**
- `config/strategy.yaml` — add v1.3 thresholds, priors, trigger parameters, and version string

**Invariant modules**
- `generate_parent_orders.py`
- `eval.py` benchmark semantics
- `run_backtest.py` orchestration model, except any log/metric exposure needed for v1.3 observability

---

## Online Decision & Scoring Design

### Execution Flow

1. Build or refresh market/event state.
2. Update ledger and working-order state from lifecycle events.
3. Compute completion-pressure and stale-order features.
4. Classify `execution_mode`.
5. Generate legal and blocked action candidates.
6. Score actions using base models plus v1.3 bonuses and penalties.
7. Select quantity using repair-aware sizing, institution size prior, and final safety clipping.
8. Log the full decision record before/after submission.

### Score Structure

For each candidate action:

`final_score = base_score + mode_bonus + trigger_bonus + institution_prior_bonus - extra_penalty`

**Base score**
- continues to use fill, keep, and toxicity model outputs
- remains the default dominant component in normal alpha-capture states

**Mode bonus**
- penalizes `WAIT` and `KEEP_EXISTING` in `COMPLETION_REPAIR`
- boosts `PLACE_PASSIVE_IMPROVE`, `CANCEL_AND_REPRICE_PASSIVE`, `PLACE_AGGRESSIVE_CROSS`, and `CANCEL_AND_CROSS` according to urgency

**Trigger bonus**
- repricing trigger boosts reprice-related actions
- cross trigger boosts aggressive-cross actions
- trigger strength scales the bonus, but does not make blocked actions legal

**Institution prior bonus**
- increases score for actions favoured by the institution-policy model in comparable states
- may modestly raise suggested quantity through the size prior, subject to hard caps

**Extra penalties**
- opportunity cost of keeping a stale order
- repeated-reprice cooldown penalty
- repeated-cross penalty
- optional action-concentration penalty to avoid pathological one-action dominance

### Quantity Logic

- repair mode may increase child-order size budget relative to v1.2
- institution size prior may tilt quantity upward or downward within configured bounds
- final quantity must still satisfy:
  - `child_qty <= available_to_send_qty`
  - round-lot constraints
  - any depth/flow participation caps
- if clipped quantity falls below `lot_size`, the order must not be submitted

---

## Logging & Observability

### Required Decision-Log Fields

- core identifiers: `trade_date`, `symbol`, `parent_order_id`, `decision_ts`
- ledger state: `target_qty`, `cum_filled_qty`, `live_working_qty`, `cancel_pending_qty`, `available_to_send_qty`
- mode state: `execution_mode`, `repair_mode_reason`
- triggers: `reprice_trigger_flag`, `reprice_trigger_reason`, `reprice_trigger_strength`, `cross_trigger_flag`, `cross_trigger_reason`, `cross_trigger_strength`
- priors: `institution_action_prior`, `institution_size_prior`
- scoring: `base_score`, `mode_bonus`, `trigger_bonus`, `institution_prior_bonus`, `extra_penalty`, `final_score`
- blocked-action diagnostics: `blocked_actions`, `blocked_reprice_reason`, `blocked_cross_reason`, other block reasons
- action outcome: `candidate_actions`, `chosen_action`, `chosen_qty`, `submitted_qty`, `fallback_reason`

### Log Integrity Requirements

- JSONL output must be line-complete and parseable without manual repair
- partial writes are not acceptable
- concurrent writers must serialize or lock writes explicitly
- malformed-line count is itself an acceptance-gated metric

### Required Analysis Outputs

- repair-mode activation rate by urgency bucket
- stale-order trigger activation rate
- reprice/cross chosen rate conditioned on trigger activation
- institution-prior alignment report comparing prior top action vs chosen action
- incomplete-order diagnostics showing missed repair windows and realized shortfall

### Monitoring Compatibility

- v1.3 backtests must continue to emit monitor lifecycle and heartbeat events when `MONITOR_SERVER_URL` is set
- monitoring integration must remain optional and degrade gracefully when the environment variable is absent

---

## Expected Improvements

### Behavioural

- lower share of `WAIT` and `KEEP_EXISTING` in stale/high-pressure slices
- non-zero chosen counts for `CANCEL_AND_REPRICE_PASSIVE` and `CANCEL_AND_CROSS`
- materially higher aggressive/reprice activity in the tail window and lagging orders

### Completion

- higher full-completion rate than v1.2
- fewer incomplete parent orders than v1.2
- lower average shortfall among remaining incomplete orders

### Price Preservation

- retain most of the v1.2 timing alpha on fully completed shared orders
- avoid collapsing into naive, uniform, always-cross behaviour

### Observability

- every repair or escalation decision is explainable from one decision-log row
- offline analysis scripts can diagnose activation gaps without re-parsing raw market data

---

## Success Criteria

### Tier 1 — Safety Gate

- **SC-001**: 100% of parent orders have `completion_rate <= 1.000`; zero violations are permitted.
- **SC-002**: Zero decision-log rows show negative `remaining_qty`, `live_working_qty`, `cancel_pending_qty`, or `available_to_send_qty`.
- **SC-003**: Zero parent orders violate `cum_filled_qty + live_working_qty + cancel_pending_qty <= target_qty + tolerance`.
- **SC-004**: Zero malformed JSONL decision-log lines across all tested dates.

### Tier 2 — Repair & Activation Gate

- **SC-005**: `CANCEL_AND_REPRICE_PASSIVE` chosen count is strictly greater than in v1.2 on the same evaluation dates.
- **SC-006**: `CANCEL_AND_CROSS` chosen count is greater than zero on the same evaluation dates.
- **SC-007**: In stale/high-pressure subsets, the combined share of `WAIT` and `KEEP_EXISTING` is lower than in v1.2.
- **SC-008**: In stale/high-pressure subsets, the combined share of reprice/cross actions is higher than in v1.2.
- **SC-009**: At least 95% of stale-order decision rows include populated mode, trigger, and block-reason fields.

### Tier 3 — Completion Gate

- **SC-010**: Full-completion rate is higher than v1.2 on the same parent-order set.
- **SC-011**: The count of incomplete parent orders is lower than v1.2 on the same parent-order set.
- **SC-012**: Mean shortfall among incomplete parent orders is lower than v1.2.

### Tier 4 — Price Preservation Gate

- **SC-013**: Price improvement on fully completed shared orders does not materially regress versus v1.2 beyond the agreed evaluation tolerance.
- **SC-014**: Child-order concentration may decrease moderately, but the action distribution must not collapse into baseline-like uniform slicing.
- **SC-015**: Aggressive escalation frequency increases in repair states without becoming the dominant action in normal alpha-capture states.

### Tier 5 — Policy Distillation & Analysis Gate

- **SC-016**: Institution prior outputs are present in at least 95% of adaptive decision rows where the prior model is configured and data is available.
- **SC-017**: The institution prior model demonstrates directional alignment: the realized chosen action is in the model’s top-3 prior actions more often than a uniform-random baseline.
- **SC-018**: All v1.3 analysis scripts run successfully on at least one validation date and produce non-empty outputs.

### Tier 6 — Resource Safety Gate

- **SC-019**: New v1.3 builders and analysis scripts complete single-date smoke runs without unbounded in-memory row accumulation.
- **SC-020**: Institution-data processing uses chunked symbol/date traversal and incremental output writes rather than materializing the entire day’s samples before flush.

---

## Experiment Plan

### Phase 1 — Preserve Safety, Add Observability

1. Extend decision logging to guarantee complete JSONL writes and add all v1.3 fields.
2. Extend `training/validate_decision_log.py` to validate new fields and preserve v1.2 safety invariants.
3. Run a v1.2-equivalent backtest with v1.3 logging enabled before new scoring behaviour is turned on.

### Phase 2 — Feature & Dataset Buildout

1. Extend state builders and symbol event cache.
2. Build `new_order_fill_v3`, `resting_keep_v3`, `toxicity_v3`, and `completion_regression_analysis`.
3. Build `institution_action_distill` from real institution data with action-space mapping and intensity labels.

### Phase 3 — Model Training

1. Retrain or version the fill model for v1.3 features.
2. Retrain the keep-value and toxicity models for v1.3 features and sampling.
3. Train institution action-type and size-prior models.
4. Record metrics, feature schemas, training ranges, and artifact paths as new versioned outputs.

### Phase 4 — Strategy Integration

1. Integrate execution mode classification.
2. Integrate reprice and cross triggers.
3. Update action scoring and quantity logic.
4. Run targeted stale/high-pressure backtests to confirm activation before full runs.

### Phase 5 — Full Validation

1. Check monitor availability via `curl -s http://localhost:8765/health`.
2. If available, run backtests with `MONITOR_SERVER_URL=http://localhost:8765`.
3. Run the standard full-date backtest and evaluation suite.
4. Run decision-log validation plus all v1.3 analysis scripts.
5. Compare v1.3 against v1.2 and baseline v1.0 on the same parent-order/date set.

---

## Performance Feedback Plan

- **Primary comparison**: v1.3 vs v1.2 on identical dates and parent orders
- **Secondary comparison**: v1.3 vs baseline v1.0 to confirm timing alpha remains present
- **Core metrics**:
  - full-completion rate
  - incomplete-order count and mean shortfall
  - action distribution overall and in stale/high-pressure subsets
  - reprice/cross trigger activation and chosen rates
  - price improvement on fully completed shared orders
  - decision-log completeness and malformed-line count
  - institution-prior availability and top-k alignment
- **Storage**:
  - `results/v1.3/results_{date}.yaml`
  - `results/v1.3/decision_log_{date}.jsonl`
  - `results/v1.3/child_orders_{date}.parquet`
  - versioned model artifacts under `models/`
  - dataset outputs under the training pipeline’s versioned output locations

---

## Acceptance Criteria

The release is accepted only if the following gates pass in order:

1. **Safety gate**: SC-001 through SC-004 must all pass with zero exceptions.
2. **Repair/activation gate**: SC-005 through SC-009 must all pass, demonstrating that dormant actions are now operational.
3. **Completion gate**: SC-010 through SC-012 must all pass, proving the repair logic improves execution completion.
4. **Price-preservation gate**: SC-013 through SC-015 must all pass, proving completion gains did not erase timing alpha.
5. **Policy/analysis gate**: SC-016 through SC-018 must all pass, proving the institution-prior and analysis toolchain are usable in practice.

Any safety failure is an unconditional FAIL. Completion improvement without safety or observability is not a valid v1.3 release.

---

## Archival Plan

- results remain versioned under `results/v1.3/`; prior experiment outputs must not be overwritten
- strategy config snapshot for validated runs is stored alongside v1.3 results
- dataset builder commands, date ranges, and source result directories are recorded as part of the training registry
- model artifacts are written as new versioned files, not in-place replacements of v1.2 models
- final status is recorded as `draft`, `testing`, `fail`, or `promoted` with date and reviewer metadata

---

## Assumptions

1. Real institution child-order data is available with enough lifecycle linkage to reconstruct cancel, replace, and cross-like behaviours for a meaningful subset of samples.
2. v1.3 will continue using the existing Python environment and dependency set already available in `../optimal_execution/.venv/`.
3. Repair-mode thresholds can start as rule-based configuration values before any later learned mode classifier is considered.
4. Institution priors are advisory only in v1.3; they influence scoring and quantity but do not become a hard controller.
5. Where existing v1.2 dataset builders are easier to extend than duplicate, the repository may preserve filenames while emitting v1.3-labelled outputs, provided schema/versioning remain explicit.
