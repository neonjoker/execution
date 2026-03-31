# Feature Specification: Adaptive TWAP v1.4 — Repair Loop Closure with v1.3 Model Reuse

**Feature Branch**: `006-adaptive-twap-v14-repair`
**Created**: 2026-03-30
**Status**: Draft
**Input**: User description: "Create a detailed spec for Adaptive TWAP v1.4 focused on repair loop closure while explicitly reusing the v1.3 models (new_order_fill_v3, resting_keep_v3, toxicity_v3, and institution_policy_prior_v1.3). The work should not retrain the main models; instead it should enable institution prior inside COMPLETION_REPAIR, replace placeholder recent fill features with real fill-progress tracking, improve trigger-to-chosen penetration for reprice/cross actions, add full pending-reprice lifecycle observability, and preserve all ledger/safety guardrails."

---

## Strategy Identity

| Field | Value |
|-------|-------|
| **Version** | v1.4 |
| **Codename** | Repair Loop Closure |
| **Parent** | Adaptive TWAP v1.3 (`005-adaptive-twap-v13`) |
| **Baseline** | Baseline TWAP v1.0 (`adaptive.enabled: false`) |
| **Status** | draft |
| **Primary Goal** | Close the repair feedback loop by enabling institution prior in COMPLETION_REPAIR, replacing placeholder fill features with live tracking, and improving trigger-to-action penetration — all without retraining core models |

---

## Problem

Adaptive TWAP v1.3 introduced execution mode classification, reprice/cross triggers, and institution policy prior. A code audit (`.doc/adaptive_twap_v1.3_code_audit_20260330.md`) confirmed that the repair loop remains structurally incomplete due to five specific, verified deficiencies:

1. **Institution prior silenced in repair mode**: The three institution prior weights for `COMPLETION_REPAIR` are configured to `0.0`, meaning the strongest new signal source added in v1.3 is absent in the exact scenario where incomplete orders cluster (70%+ of incomplete orders enter repair mode).

2. **Config weights suppress trigger-to-action penetration**: Repair-related scoring parameters (`repair_cross_bonus`, `repair_keep_penalty`, `cross_trigger_bonus`, `reprice_trigger_bonus`) are set 2-5x lower than the constructor defaults they override, making it arithmetically near-impossible for `CANCEL_AND_CROSS` or `CANCEL_AND_REPRICE_PASSIVE` to outscore `KEEP_EXISTING` even when triggers fire.

3. **Recent fill features are dead placeholders**: `recent_fill_qty_10s` is hardcoded to `0` and `recent_fill_progress_ratio` is hardcoded to `1.0` in the state builder, causing the `progress_shortfall` component of the execution-mode pressure score to be permanently zero — a fully inactive parameter.

4. **Cross trigger structurally gated to repair mode**: The configured `cross_trigger_threshold` of `0.95` exceeds the theoretical maximum strength achievable outside `COMPLETION_REPAIR` mode (`0.90`), meaning cross trigger can never fire in `ALPHA_CAPTURE` — an undocumented structural constraint.

5. **Pending-reprice silent drop**: When `CANCEL_AND_REPRICE_PASSIVE` or `CANCEL_AND_CROSS` is chosen but the re-place quantity falls below lot size after safety clipping, the pending action is discarded with no log entry, no blocked reason, and no diagnostic trace.

These are not modelling failures — they are configuration, feature engineering, and observability gaps. The core models (fill, keep, toxicity, institution prior) remain valid and should not be retrained for this iteration.

---

## Hypothesis

If v1.4 enables institution prior in repair mode, replaces placeholder fill-progress features with real tracking, adjusts repair scoring weights to allow trigger-to-action penetration, and adds full pending-reprice lifecycle logging — all while reusing the v1.3 trained models and preserving ledger/safety guardrails — then the system will:

1. Increase full completion rate and reduce incomplete-order shortfall relative to v1.3 without permitting overfill.
2. Produce materially higher chosen counts for `CANCEL_AND_REPRICE_PASSIVE` and `CANCEL_AND_CROSS` in stale/high-pressure subsets.
3. Enable the execution-mode classifier to respond to actual fill-progress velocity rather than a static placeholder, improving repair entry/exit timing.
4. Provide complete diagnostic traceability for every pending-reprice lifecycle and every repair-mode decision.
5. Preserve timing alpha demonstrated in v1.3 by keeping model inference identical and limiting changes to scoring weights, state features, and control flow.

---

## Template Reference

- **Primary baseline**: Baseline TWAP v1.0 semantics remain unchanged when `adaptive.enabled: false`.
- **Parent template**: v1.3 (`005-adaptive-twap-v13`) provides the authoritative execution mode classifier, trigger modules, institution prior integration, and all scoring infrastructure.
- **Model files**: v1.4 MUST load and use `fill_model_v1.3.pkl`, `resting_keep_model_v1.3.pkl`, `toxicity_model_v1.3.pkl`, and `institution_policy_prior_v1.3.pkl` without modification.
- **Invariant components**: `generate_parent_orders.py`, `eval.py` benchmark definitions, results versioning under `results/{version}/`, and monitor integration conventions remain unchanged.
- **Data dependency chain**: `parent_orders -> backtest -> child_orders -> datasets -> models -> execution` remains mandatory.

---

## Benchmark Delta

- **Primary metric**: completion improvement versus v1.3, measured by full-completion rate and incomplete-order shortfall.
- **Safety gate**: zero parent orders with `completion_rate > 1.000`; zero ledger invariant violations.
- **Model reuse gate**: v1.4 must load and run with v1.3 model files; no new model files may be introduced as a blocking dependency.
- **Behaviour gate**: reprice/cross chosen counts must be materially higher than v1.3 in stale/high-pressure subsets.
- **Fill-progress gate**: `recent_fill_qty_10s` and `recent_fill_progress_ratio` must reflect actual fill activity, not placeholders.
- **Observability gate**: every pending-reprice lifecycle must have a log trail; no silent drops.
- **Price-preservation gate**: timing alpha on fully completed shared orders must not collapse into baseline-like uniform execution.
- **Priority order**: Safety > Model Reuse > Completion > Behaviour > Fill Progress > Observability > Price Preservation.

---

## User Scenarios & Testing

### User Story 1 — Enable Institution Prior in Repair Mode (Priority: P1)

As an execution engineer, I need institution policy prior to actively contribute to action scoring during `COMPLETION_REPAIR` mode, so that the strategy can leverage institutional behaviour patterns when deciding whether to reprice, cross, or continue waiting under completion pressure.

**Why this priority**: The institution prior model is already trained and deployed but contributes zero signal in the exact scenario where 70%+ of incomplete orders occur. Enabling it with conservative weights is the highest-leverage single change.

**Independent Test**: Run a v1.4 backtest and confirm that repair-mode decision-log entries show non-zero `institution_prior_bonus` values, and that the prior influences action ranking in at least some repair decisions.

**Acceptance Scenarios**:

1. **Given** a parent order in `COMPLETION_REPAIR` mode, **When** the scorer computes `institution_prior_bonus` for each candidate action, **Then** the bonus uses non-zero `institution_prior_repair_weight`, `institution_size_prior_repair_weight`, and `institution_top_action_repair_bonus` values from config.
2. **Given** a repair-mode decision where institution prior favours `CANCEL_AND_REPRICE_PASSIVE`, **When** the prior's top action matches the trigger-active candidate, **Then** the decision log shows both the prior contribution and the trigger bonus as separate non-zero components in the chosen action's score decomposition.
3. **Given** any v1.4 backtest result, **When** `validate_decision_log.py` runs, **Then** zero safety violations are reported and the prior bonus field is populated for all repair-mode rows.

---

### User Story 2 — Replace Placeholder Fill-Progress Features with Real Tracking (Priority: P2)

As a quantitative researcher, I need `recent_fill_qty_10s` and `recent_fill_progress_ratio` to reflect the actual child-order fill flow from the past 10 seconds, so that the execution-mode classifier's pressure score responds to real-time fill velocity rather than a hardcoded neutral value.

**Why this priority**: The `progress_shortfall` term in the pressure score is permanently zero, making the execution-mode classifier blind to recent fill feedback. This prevents the repair loop from sensing whether its interventions are working.

**Independent Test**: Run a single-date backtest and verify that `recent_fill_qty_10s` varies across decision points (non-constant), and that `progress_shortfall` in the execution-mode output is non-zero for at least some lagging orders.

**Acceptance Scenarios**:

1. **Given** a parent order that received a 500-share fill 3 seconds ago, **When** the state builder computes features, **Then** `recent_fill_qty_10s` includes that 500 shares and `recent_fill_progress_ratio` reflects the fill relative to the expected fill need over 10 seconds.
2. **Given** a parent order with no fills in the last 10 seconds during `COMPLETION_REPAIR`, **When** the execution-mode classifier computes pressure, **Then** `progress_shortfall` is positive and contributes to `pressure_score`, potentially strengthening the repair signal.
3. **Given** a parent order that was lagging but just received a large fill, **When** the state builder recomputes features on the next timer tick, **Then** `recent_fill_progress_ratio` rises, reducing `progress_shortfall` and potentially de-escalating repair intensity.

---

### User Story 3 — Improve Trigger-to-Chosen Penetration for Reprice and Cross (Priority: P3)

As an execution engineer, I need the scoring weights to be rebalanced so that when reprice or cross triggers fire in repair mode, the corresponding actions can actually win the score competition against `KEEP_EXISTING` and `WAIT`, rather than being arithmetically suppressed by overly conservative config values.

**Why this priority**: Code audit confirmed that with current config, `CANCEL_AND_CROSS` faces a -0.42 base penalty (churn + cost) but can accumulate at most +0.23 bonus (repair + trigger), making it structurally unable to win. Adjusting config weights to the designed operating range is necessary before any repair behavior improvement can be observed.

**Independent Test**: Run a v1.4 backtest over the standard evaluation dates and compare trigger-fire-to-chosen-action conversion rates against v1.3. In stale/high-pressure subsets, `CANCEL_AND_REPRICE_PASSIVE` chosen count should be materially higher, and `CANCEL_AND_CROSS` chosen count should exceed single digits.

**Acceptance Scenarios**:

1. **Given** a resting order with `reprice_trigger_flag == 1` and `reprice_trigger_strength >= 0.85`, **When** the scorer evaluates candidates in repair mode, **Then** `CANCEL_AND_REPRICE_PASSIVE` has a realistic chance of outscoring `KEEP_EXISTING` (the total score gap between them is not structurally predetermined).
2. **Given** a high-pressure repair state with `cross_trigger_flag == 1`, **When** the scorer evaluates candidates, **Then** `CANCEL_AND_CROSS` score is competitive with `KEEP_EXISTING` after mode bonus, trigger bonus, and institution prior bonus are applied.
3. **Given** config weight adjustments, **When** the full evaluation-date backtest is run, **Then** the aggregate `CANCEL_AND_REPRICE_PASSIVE` chosen count is at least double the v1.3 count, and `CANCEL_AND_CROSS` chosen count is at least 50.

---

### User Story 4 — Full Pending-Reprice Lifecycle Observability (Priority: P4)

As a backtest engineer, I need the system to log every stage of the pending-reprice lifecycle — creation, execution, and drop — so that post-hoc analysis can distinguish between "trigger fired but scorer rejected" and "scorer chose reprice but execution dropped it silently."

**Why this priority**: Without this, it is impossible to diagnose whether low reprice/cross counts are a scoring problem or a dispatch/execution problem.

**Independent Test**: Run a backtest and parse decision logs to verify that every `CANCEL_AND_*` chosen action has a corresponding lifecycle record, and that no `_pending_reprice` drop occurs without a logged reason.

**Acceptance Scenarios**:

1. **Given** a `CANCEL_AND_REPRICE_PASSIVE` action is chosen by the scorer, **When** the execution path queues a pending reprice, **Then** the decision log records `pending_reprice_created_ts` and `pending_reprice_action_type`.
2. **Given** a pending reprice is ready to execute and the re-place succeeds, **When** the child order is submitted, **Then** the log records `pending_reprice_execute_ts`.
3. **Given** a pending reprice where the re-place quantity falls below lot size after safety clipping, **When** the system discards the pending action, **Then** the log records `pending_reprice_drop_reason` with the specific cause (e.g., `qty_below_lot_after_clip`, `cancel_not_confirmed`, `available_qty_exhausted`).

---

### Edge Cases

- **Cancel pending during repair**: Repair mode must not bypass the rule that `cancel_pending_qty` remains occupied until confirmation; the pending reprice waits for confirmation, never sends a new order while cancel is unresolved.
- **Stale but inventory-exhausted**: If an order is stale but `available_to_send_qty < lot_size`, reprice and cross actions must remain blocked even in repair mode with prior support, and the block reason must be logged.
- **Multiple consecutive trigger fires**: If reprice trigger fires repeatedly across consecutive timer ticks for the same parent order, repeat-reprice penalty must still apply to prevent churn.
- **Fill-progress ratio during lunch break**: Rolling fill tracking must reset at the session break (11:30-13:00) to prevent pre-lunch fills from inflating afternoon progress ratios.
- **Prior disagrees with trigger**: If institution prior strongly favours `KEEP_EXISTING` but cross trigger fires, the scorer must resolve this via the additive score formula, not by overriding either signal.
- **Baseline isolation**: If `adaptive.enabled: false`, no fill-progress tracking, repair prior weights, or pending-reprice logging may affect the baseline path.
- **Cross trigger in non-repair mode**: With current threshold (0.95) exceeding the non-repair maximum (0.90), cross trigger cannot fire in `ALPHA_CAPTURE`. This is acceptable and documented, not a defect to fix in v1.4.

---

## Requirements

### Functional Requirements

**Model Reuse**

- **FR-001**: v1.4 MUST load and execute with the v1.3 model files: `fill_model_v1.3.pkl`, `resting_keep_model_v1.3.pkl`, `toxicity_model_v1.3.pkl`, and `institution_policy_prior_v1.3.pkl` without any modification to model file format or feature contract.
- **FR-002**: No new model file may be introduced as a blocking dependency for v1.4 functionality. All scoring improvements must come from config, state features, and scoring logic changes.
- **FR-003**: Model path references in `config/strategy.yaml` MUST remain compatible with v1.3 model filenames. Version aliasing (e.g., pointing `v1.4` config to `v1.3` model files) is permitted.

**Safety Preservation**

- **FR-004**: v1.4 MUST reuse the v1.2/v1.3 ledger, state machine, and safety checks as the authoritative safety layer.
- **FR-005**: The system MUST continue to compute `available_to_send_qty = max(0, target_qty - cum_filled_qty - live_working_qty - cancel_pending_qty)` and MUST reject or clip any action that would violate this bound.
- **FR-006**: No v1.4 feature — including repair prior activation, weight rebalancing, or fill-progress tracking — may override ledger clipping, lot-size checks, or cancel-pending occupancy rules.
- **FR-007**: The baseline TWAP path (`adaptive.enabled: false`) MUST remain free of all v1.4 adaptive features.

**Institution Prior in Repair Mode**

- **FR-008**: The scorer MUST apply non-zero `institution_prior_repair_weight`, `institution_size_prior_repair_weight`, and `institution_top_action_repair_bonus` values when `execution_mode == COMPLETION_REPAIR`.
- **FR-009**: Repair-mode prior weights MUST be independently configurable from alpha-capture-mode prior weights in `config/strategy.yaml`.
- **FR-010**: Institution prior in repair mode MUST NOT bypass safety filters or directly force an action. It participates through the additive score formula only.

**Fill-Progress Tracking**

- **FR-011**: The state builder MUST replace the hardcoded `recent_fill_qty_10s = 0` with the actual sum of child-order fills received in the trailing 10 seconds for the parent order.
- **FR-012**: The state builder MUST replace the hardcoded `recent_fill_progress_ratio = 1.0` with a ratio that compares recent fill velocity to the expected fill rate needed to stay on schedule.
- **FR-013**: The execution-mode classifier's `progress_shortfall` term MUST reflect actual fill velocity and MUST NOT be permanently zero.
- **FR-014**: Fill-progress rolling windows MUST reset at the session break (11:30-13:00) to prevent pre-lunch fills from inflating afternoon progress ratios.

**Trigger-to-Action Penetration**

- **FR-015**: The scorer's repair-mode scoring weights (`repair_keep_penalty`, `repair_cross_bonus`, `repair_passive_bonus`, `reprice_trigger_bonus`, `cross_trigger_bonus`) MUST be set to values where `CANCEL_AND_REPRICE_PASSIVE` and `CANCEL_AND_CROSS` are not structurally predetermined to lose against `KEEP_EXISTING` when their respective triggers fire.
- **FR-016**: Config weight changes MUST be documented with rationale and MUST be validated through backtest comparison against v1.3 on the standard evaluation dates.
- **FR-017**: Weight adjustments MUST preserve the priority ordering: safety constraints > completion repair > trigger responsiveness > price preservation.

**Pending-Reprice Lifecycle Observability**

- **FR-018**: Every `CANCEL_AND_*` action chosen by the scorer MUST produce a `pending_reprice_created` log entry with timestamp and action type.
- **FR-019**: Every successful re-place execution of a pending reprice MUST produce a `pending_reprice_executed` log entry with timestamp.
- **FR-020**: Every dropped pending reprice MUST produce a `pending_reprice_dropped` log entry with a specific reason code (e.g., `qty_below_lot`, `cancel_not_confirmed_timeout`, `available_qty_exhausted`).
- **FR-021**: The decision-log validation script MUST check pending-reprice lifecycle completeness: every created pending reprice must have exactly one matching executed or dropped record.

**Logging and Diagnostics**

- **FR-022**: Repair-mode decision entries MUST include `institution_prior_bonus` as a non-zero field when prior contributes to the score.
- **FR-023**: Execution-mode output MUST include `pressure_score_components` showing the individual contribution of lag, rate, stale, progress, and tail terms.
- **FR-024**: New or updated analysis scripts MUST support: repair-mode prior alignment analysis, trigger penetration analysis, and pending-reprice failure analysis.

### Key Entities

- **Fill-Progress State**: Rolling 10-second tracking of child-order fills per parent order, producing `recent_fill_qty_10s` and `recent_fill_progress_ratio` as live state features.
- **Repair Prior Configuration**: Independent set of institution prior weights (`institution_prior_repair_weight`, `institution_size_prior_repair_weight`, `institution_top_action_repair_bonus`) that govern prior influence specifically during `COMPLETION_REPAIR` mode.
- **Pending-Reprice Lifecycle**: Auditable state machine for deferred re-place actions, tracking creation, execution, and drop with reason codes and timestamps.
- **Pressure Score Components**: Decomposed execution-mode pressure showing individual contributions from lag pressure, required rate, stale score, progress shortfall, and tail risk.

---

## Success Criteria

### Measurable Outcomes

- **SC-001**: Zero parent orders with completion rate exceeding 100% across all evaluation dates (safety invariant).
- **SC-002**: Full completion rate is equal to or higher than v1.3 across the standard evaluation dates (20251215-20251218).
- **SC-003**: Incomplete-order average shortfall is lower than v1.3 (indicating repair interventions are effective).
- **SC-004**: `CANCEL_AND_REPRICE_PASSIVE` chosen count is at least double the v1.3 four-day aggregate (v1.3: 2,459).
- **SC-005**: `CANCEL_AND_CROSS` chosen count exceeds 50 across the four evaluation days (v1.3: 5).
- **SC-006**: `recent_fill_qty_10s` is non-zero in at least 30% of decision points where fills occurred in the trailing 10 seconds.
- **SC-007**: `progress_shortfall` in execution-mode output is non-zero in at least 10% of repair-mode decision points.
- **SC-008**: Zero pending-reprice silent drops — every created pending reprice has a matching executed or dropped log entry.
- **SC-009**: Timing alpha (TWAP saving mean) does not regress more than 1bp versus v1.3 on the shared fully-completed order set.
- **SC-010**: All v1.4 backtests load and run with v1.3 model files; no new `.pkl` model files are required.

---

## Assumptions

- v1.3 model files (`fill_model_v1.3.pkl`, `resting_keep_model_v1.3.pkl`, `toxicity_model_v1.3.pkl`, `institution_policy_prior_v1.3.pkl`) remain available and compatible with the current feature contracts.
- The `StateBuilder.build()` method has access to the parent order's recent fill history through the `po` object or through an auxiliary tracking structure passed at call time.
- Config weight adjustments (repair bonuses, keep penalties, trigger bonuses) are treated as tunable parameters validated through backtest comparison, not as fixed constants.
- The standard evaluation dates (20251215-20251218) and `eval.py` remain the authoritative comparison surface.
- Fill-progress tracking introduces negligible computational overhead since it only needs to maintain a small rolling buffer of recent fill events per parent order.
- The existing pending-reprice mechanism (`_pending_reprice` dict in `twap_strategy.py`) continues to use the two-step cancel-then-resubmit approach for safety; v1.4 does not make this atomic but adds full observability.
