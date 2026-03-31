# Data Model: Adaptive TWAP v1.4 — Repair Loop Closure

**Branch**: `006-adaptive-twap-v14-repair` | **Date**: 2026-03-30

---

## 1. Modified State Dict Fields

The state dict produced by `StateBuilder.build()` retains all v1.3 fields. Two fields change from placeholder to live values:

| Field | Type | v1.3 Value | v1.4 Value | Source |
|-------|------|------------|------------|--------|
| `recent_fill_qty_10s` | int | `0` (hardcoded) | Actual child-order fill volume in trailing 10s | Fill tracker in `twap_strategy.py` |
| `recent_fill_progress_ratio` | float | `1.0` (hardcoded) | `recent_fill_qty_10s / max(required_rate_to_complete * 10.0, eps)` | Computed in `StateBuilder.build()` |

No new state dict fields are added. No fields are removed. The model feature contract is unchanged because these keys already existed in v1.3 state dicts — only their values change.

---

## 2. Fill Tracker Buffer (New Internal Structure)

Maintained per parent order inside `twap_strategy.py`. Not persisted; lives in process memory during backtest.

| Field | Type | Description |
|-------|------|-------------|
| `parent_order_id` | str | Key for the buffer |
| `fill_events` | deque of `(timestamp: float, qty: int)` | Rolling buffer of recent fills, ordered by time |
| `window_sec` | float | Rolling window size (10.0 seconds) |

**Operations**:
- `record_fill(parent_order_id, timestamp, qty)`: Append fill event
- `get_recent_fill_qty(parent_order_id, now, window_sec)`: Sum fills in `(now - window_sec, now]`, evicting expired entries
- **Session break**: All entries with `timestamp < 13:00:00` are evicted when `now >= 13:00:00`

---

## 3. Execution Mode Output (Extended)

`classify_execution_mode()` return dict adds one new key:

| Field | Type | v1.3 | v1.4 |
|-------|------|------|------|
| `execution_mode` | str | Present | Unchanged |
| `repair_mode_reason` | str | Present | Unchanged |
| `pressure_score` | float | Present | Unchanged |
| `tail_risk_score` | float | Present | Unchanged |
| `late_stage_gate` | int | Present | Unchanged |
| `pressure_score_components` | dict | **Not present** | **New** |

### `pressure_score_components` structure

| Key | Type | Description |
|-----|------|-------------|
| `lag_pressure` | float | `lag_weight * max(0, -schedule_gap_ratio)` |
| `rate_pressure` | float | `rate_weight * required_rate` |
| `stale_pressure` | float | `stale_weight * stale_score` |
| `progress_shortfall` | float | `progress_weight * max(0, 1 - recent_fill_progress_ratio)` |
| `tail_pressure` | float | `tail_weight * tail_flag_or_risk` |

---

## 4. Pending-Reprice Lifecycle Events (New Log Records)

Three event types added to the decision-log JSONL stream. Each is a standalone JSON line with a `log_type` discriminator.

### 4.1 `pending_reprice_created`

| Field | Type | Description |
|-------|------|-------------|
| `log_type` | str | `"pending_reprice_created"` |
| `ts` | str | ISO timestamp |
| `trade_date` | str | Trading date |
| `parent_order_id` | str | Parent order ID |
| `symbol` | str | Instrument symbol |
| `action_type` | str | `CANCEL_AND_REPRICE_PASSIVE` or `CANCEL_AND_CROSS` |
| `target_qty` | int | Intended re-place quantity |
| `target_price` | float | Intended re-place price |
| `cancel_cl_id` | str | cl_id of the order being cancelled |

### 4.2 `pending_reprice_executed`

| Field | Type | Description |
|-------|------|-------------|
| `log_type` | str | `"pending_reprice_executed"` |
| `ts` | str | ISO timestamp |
| `trade_date` | str | Trading date |
| `parent_order_id` | str | Parent order ID |
| `symbol` | str | Instrument symbol |
| `actual_qty` | int | Submitted quantity (after safety clip) |
| `actual_price` | float | Submitted price |
| `latency_ms` | float | Time from created to executed (milliseconds) |

### 4.3 `pending_reprice_dropped`

| Field | Type | Description |
|-------|------|-------------|
| `log_type` | str | `"pending_reprice_dropped"` |
| `ts` | str | ISO timestamp |
| `trade_date` | str | Trading date |
| `parent_order_id` | str | Parent order ID |
| `symbol` | str | Instrument symbol |
| `drop_reason` | str | One of: `qty_below_lot`, `cancel_not_confirmed`, `available_qty_exhausted`, `superseded_by_new_action` |
| `original_action_type` | str | The action type that was queued |
| `original_target_qty` | int | The intended quantity |

---

## 5. Config Changes (strategy.yaml)

Fields modified (existing keys, new values):

| Key | v1.3 Value | v1.4 Value | Rationale |
|-----|------------|------------|-----------|
| `version` | `v1.3_stoploss` | `v1.4` | New version |
| `institution_prior_repair_weight` | `0.0` | `0.05` | Enable prior in repair |
| `institution_size_prior_repair_weight` | `0.0` | `0.03` | Enable size prior in repair |
| `institution_top_action_repair_bonus` | `0.0` | `0.01` | Enable top-action bonus in repair |
| `repair_keep_penalty` | `0.05` | `0.15` | Increase penalty for passive waiting in repair |
| `repair_cross_bonus` | `0.08` | `0.20` | Increase reward for crossing in repair |
| `repair_passive_bonus` | `0.05` | `0.12` | Increase reward for repricing in repair |
| `reprice_trigger_bonus` | `0.08` | `0.15` | Strengthen trigger-to-action penetration |
| `cross_trigger_bonus` | `0.12` | `0.20` | Strengthen trigger-to-action penetration |

No new config keys are added. No keys are removed.

---

## 6. Decision Log Schema Changes

The main adaptive decision record (existing `log_type` = implicit/absent) gains one new field:

| Field | Type | v1.3 | v1.4 |
|-------|------|------|------|
| `pressure_score_components` | dict | Not present | New (from execution_mode output) |

All other existing decision-log fields remain unchanged. The three pending-reprice lifecycle events (§4) are new record types in the same JSONL stream.

---

## 7. Validation Script Changes

`training/validate_decision_log.py` adds one new check:

| Check | Description |
|-------|-------------|
| `pending_reprice_lifecycle_complete` | Every `pending_reprice_created` must have exactly one matching `pending_reprice_executed` or `pending_reprice_dropped` by `parent_order_id` + `cancel_cl_id` |

Existing checks (safety invariants, field completeness, malformed JSON) remain unchanged.
