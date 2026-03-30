# Data Model: Adaptive TWAP v1.3 (Repair)

**Branch**: `005-adaptive-twap-v13`
**Date**: 2026-03-28

---

## 1. Execution Mode Record

Per decision point, v1.3 introduces a first-class execution-mode record.

| Field | Type | Description |
|-------|------|-------------|
| `execution_mode` | enum | `ALPHA_CAPTURE` or `COMPLETION_REPAIR` |
| `repair_mode_reason` | str | Machine-readable explanation for why repair mode is active or inactive |
| `pressure_score` | float | Internal summary of lag/urgency pressure used for logging and threshold analysis |
| `tail_risk_score` | float | Internal summary of remaining-time risk |

**Validation rules**:

- `execution_mode` must be present on every adaptive decision row.
- `repair_mode_reason` must be populated whenever `adaptive.enabled: true`.
- Repair mode must not affect the baseline path.

---

## 2. Trigger State Record

Each adaptive decision row may carry two trigger records.

### 2a. Reprice Trigger

| Field | Type | Description |
|-------|------|-------------|
| `reprice_trigger_flag` | int | 1 if stale-order repricing should be score-competitive |
| `reprice_trigger_strength` | float | Continuous trigger strength used by the scorer |
| `reprice_trigger_reason` | str | Primary reason code |
| `blocked_reprice_reason` | str? | Reason repricing was blocked if attractive but illegal |

### 2b. Cross Trigger

| Field | Type | Description |
|-------|------|-------------|
| `cross_trigger_flag` | int | 1 if aggressive escalation should be score-competitive |
| `cross_trigger_strength` | float | Continuous trigger strength used by the scorer |
| `cross_trigger_reason` | str | Primary reason code |
| `blocked_cross_reason` | str? | Reason crossing was blocked if attractive but illegal |

**Validation rules**:

- Trigger fields must exist on every adaptive decision row, even if set to neutral defaults.
- If a trigger flag is `1` and the corresponding action is blocked, the block reason must be present.

---

## 3. Extended Decision State

v1.3 reuses the v1.2 state and extends it with repair-oriented fields.

### 3a. Completion Pressure Features

| Field | Type | Description |
|-------|------|-------------|
| `time_ratio` | float | Elapsed execution-window fraction |
| `completion_ratio` | float | Filled fraction of target |
| `schedule_gap_qty` | int | Difference between realized progress and schedule baseline |
| `schedule_gap_ratio` | float | Normalized schedule gap |
| `remaining_qty` | int | Remaining target quantity |
| `remaining_trading_sec` | float | Remaining executable time |
| `required_rate_to_complete` | float | Remaining quantity divided by remaining time |
| `recent_fill_qty_10s` | int | Quantity filled in recent horizon |
| `recent_fill_progress_ratio` | float | Recent fill rate relative to target pace |
| `tail_window_flag` | int | 1 when in tail phase |
| `high_pressure_flag` | int | 1 when repair pressure threshold is exceeded |

### 3b. Resting Order / Staleness Features

| Field | Type | Description |
|-------|------|-------------|
| `active_order_exists` | int | 1 if a working or cancel-requested child order exists |
| `active_order_age_sec` | float | Age of current active order |
| `active_order_remaining_qty` | int | Remaining active child quantity |
| `active_partial_fill_ratio` | float | Filled share of active child |
| `active_order_price_offset_ticks` | float | Price offset versus current best |
| `is_still_best` | int | 1 if still at best price |
| `levels_behind_best` | int | Queue-loss / price-loss proxy |
| `time_since_last_fill_sec` | float | Fill recency metric |
| `working_qty_ratio_to_parent` | float | Active quantity divided by parent target |
| `working_qty_ratio_to_depth1` | float | Active quantity divided by opposite depth |
| `active_order_stale_score` | float | Composite stale-order severity |
| `active_order_lost_priority_score` | float | Composite queue/priority loss signal |

### 3c. Ledger Features

| Field | Type | Description |
|-------|------|-------------|
| `target_qty` | int | Parent target |
| `cum_filled_qty` | int | Confirmed cumulative fill |
| `live_working_qty` | int | Working quantity from ledger |
| `cancel_pending_qty` | int | Cancel-pending quantity from ledger |
| `available_to_send_qty` | int | Hard upper bound for new quantity |

### 3d. Institution Alignment Features

| Field | Type | Description |
|-------|------|-------------|
| `institution_parent_progress` | float | Institution parent progress ratio in institution samples |
| `institution_child_count_so_far` | int | Institution child count so far |
| `institution_recent_cancel_count` | int | Recent institution cancel intensity |
| `institution_recent_fill_qty` | int | Recent realized institution fills |

**Validation rules**:

- Online and offline computation of the shared fields must be semantically aligned.
- Session-boundary resets must prevent pre-lunch data leakage into the afternoon session.

---

## 4. Institution Decision Sample

This entity is the core row type for `institution_action_distill`.

| Field | Type | Description |
|-------|------|-------------|
| `trade_date` | str | Trading date |
| `symbol` | str | Instrument identifier |
| `institution_parent_id` | str | Institution parent/task identifier |
| `decision_ts` | datetime | Sample timestamp |
| `action_label` | enum | One of the unified v1.3 actions |
| `inst_child_qty` | int | Raw institution child quantity if an action occurred |
| `inst_child_qty_ratio_remaining` | float | Child qty divided by remaining parent qty |
| `inst_child_qty_ratio_depth1` | float | Child qty divided by opposite depth |
| `inst_child_qty_ratio_trade10s` | float | Child qty divided by recent trade flow |
| `has_active_order` | int | Whether institution had an active order at `decision_ts` |
| `sample_type` | enum | `EVENT` or `BLANK_INTERVAL` |

**State relationship**:

- Includes the same core market, pressure, regime, and working-order features used online.
- May include institution-only augmentation fields, but must preserve online/action-space compatibility.

**Validation rules**:

- Samples with ambiguous lifecycle mapping must be dropped or explicitly marked unusable.
- `action_label` must map to one of the supported online actions only.

---

## 5. Institution Prior Output

Runtime inference object returned by `models/institution_policy_prior.py`.

| Field | Type | Description |
|-------|------|-------------|
| `action_prior` | dict[str, float] | Per-action score/probability map |
| `top_action` | str | Highest-priority action under the institution prior |
| `size_prior_ratio` | float | Suggested bounded size multiplier or ratio |
| `is_loaded` | int | 1 if model loaded successfully |

**Validation rules**:

- If the model is unavailable, `action_prior` must fall back to safe neutral defaults rather than raising runtime errors.
- `size_prior_ratio` must be bounded before any quantity logic consumes it.

---

## 6. Completion Regression Record

Diagnostic entity for failed or incomplete v1.2 orders.

| Field | Type | Description |
|-------|------|-------------|
| `trade_date` | str | Trading date |
| `symbol` | str | Instrument identifier |
| `parent_order_id` | str | Parent order |
| `lag_onset_ts` | datetime | First time lag threshold was crossed |
| `stale_segments` | list | Windows where the active order was materially stale |
| `missed_reprice_windows` | list | Windows where repricing likely should have activated |
| `missed_cross_windows` | list | Windows where crossing likely should have activated |
| `estimated_repair_opportunity_qty` | int | Diagnostic estimate of recoverable quantity |
| `final_shortfall_qty` | int | Final incomplete quantity |

**Usage rule**:

- This entity belongs to analysis/threshold tuning only and must not be mixed into supervised training outputs.

---

## 7. Extended Decision Log Record

Per adaptive decision, the log schema must contain:

| Group | Required Fields |
|-------|-----------------|
| Identity | `trade_date`, `symbol`, `parent_order_id`, `decision_ts` |
| Ledger | `target_qty`, `cum_filled_qty`, `live_working_qty`, `cancel_pending_qty`, `available_to_send_qty` |
| Mode | `execution_mode`, `repair_mode_reason` |
| Triggers | `reprice_trigger_*`, `cross_trigger_*`, blocked reasons |
| Priors | `institution_action_prior`, `institution_size_prior` |
| Scoring | `base_score`, `mode_bonus`, `trigger_bonus`, `institution_prior_bonus`, `extra_penalty`, `final_score` |
| Actions | `candidate_actions`, `blocked_actions`, `chosen_action`, `chosen_qty`, `submitted_qty`, `fallback_reason` |

**Validation rules**:

- The JSONL file must be line-complete and parseable.
- Missing mode/trigger/prior fields count as validation failures for adaptive rows.

---

## 8. Dataset Outputs

### 8a. `new_order_fill_v3`

One row per real submitted child order.

Key fields:

- identity: `trade_date`, `symbol`, `parent_order_id`, `child_order_id`, `submit_ts`
- features: market state, completion pressure, ledger state, action attributes
- labels: `fill_qty_5s`, `fill_prob_5s`, `fill_ratio_5s`, `fill_qty_10s`

### 8b. `resting_keep_v3`

One row per sampled observation during a real working order lifetime.

Key fields:

- identity: `trade_date`, `symbol`, `parent_order_id`, `child_order_id`, `observe_ts`
- features: market state, completion pressure, ledger state, resting-order state
- labels: `keep_fill_qty_3s`, `keep_fill_prob_3s`, `keep_fill_qty_5s`, `keep_fill_prob_5s`

### 8c. `toxicity_v3`

One row per strategy decision sample.

Key fields:

- identity: `trade_date`, `symbol`, `parent_order_id`, `decision_ts`
- features: market state, flow features, regime, completion pressure
- labels: `signed_microprice_drift_5s_bp`, `signed_mid_drift_5s_bp`, `signed_mid_drift_10s_bp`, `adverse_selection_bp`

### 8d. `institution_action_distill`

One row per institution decision sample.

Key fields:

- identity: `trade_date`, `symbol`, `institution_parent_id`, `decision_ts`
- features: shared online state plus institution-specific augmentation
- labels: action label + quantity/intensity labels

### 8e. `completion_regression_analysis`

One row per reconstructed diagnostic decision sample for incomplete v1.2 orders.

**Split rule for training datasets**:

- train/validation/test splits must remain chronological by date
- no future dates may be used in feature computation or labels
