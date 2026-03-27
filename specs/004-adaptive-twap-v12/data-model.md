# Data Model: Adaptive TWAP v1.2 (Ledger)

**Branch**: `004-adaptive-twap-v12`
**Date**: 2026-03-25

---

## 1. Execution Ledger (`InventoryLedger`)

### Per-Parent-Order Fields

| Field | Type | Description |
|-------|------|-------------|
| `parent_order_id` | str | Unique parent order identifier |
| `target_qty` | int | Total volume to execute |
| `cum_filled_qty` | int | Cumulative confirmed fills |
| `live_working_qty` | int | Volume in WORKING child orders (confirmed working, not cancel-requested) |
| `cancel_pending_qty` | int | Volume in CANCEL_REQUESTED child orders (not yet confirmed cancelled) |
| `rejected_qty` | int | Volume in orders rejected by exchange |
| `available_to_send_qty` | int | `max(0, target_qty − cum_filled_qty − live_working_qty − cancel_pending_qty)` |
| `last_accounting_ts` | datetime | Timestamp of last ledger update |

**Validation invariants (must hold at all times):**
- `cum_filled_qty <= target_qty`
- `available_to_send_qty >= 0`
- `live_working_qty >= 0`
- `cancel_pending_qty >= 0`
- `cum_filled_qty + live_working_qty + cancel_pending_qty <= target_qty`

### Ledger Update Events

| Event | Action |
|-------|--------|
| New child order placed (before send) | `available_to_send_qty -= child_qty` (pre-flight check: must be >= child_qty) |
| Child order acknowledged (SUBMITTED → WORKING) | `live_working_qty += child_qty` |
| Cancel requested on child | `live_working_qty -= remaining_qty; cancel_pending_qty += remaining_qty` |
| Cancel confirmed | `cancel_pending_qty -= cancelled_qty; available_to_send_qty += cancelled_qty` |
| Fill confirmed (partial) | `live_working_qty -= fill_qty; cum_filled_qty += fill_qty` |
| Fill confirmed (terminal/full) | Transition child to TERMINAL |
| Order rejected | `live_working_qty -= rejected_qty; rejected_qty += rejected_qty` |

---

## 2. Order State Machine (`OrderStateMachine`)

### Per-Child-Order Fields

| Field | Type | Description |
|-------|------|-------------|
| `cl_id` | str | Strategy-assigned client order ID |
| `parent_order_id` | str | Parent order this child belongs to |
| `state` | enum | One of: SUBMITTED, WORKING, CANCEL_REQUESTED, TERMINAL |
| `terminal_reason` | str? | `filled` | `cancelled` | `rejected` — set on TERMINAL transition |
| `requested_qty` | int | Quantity placed |
| `confirmed_working_qty` | int | Quantity confirmed working (= requested_qty for simple orders) |
| `cum_child_fill_qty` | int | Cumulative fills on this child |
| `remaining_qty` | int | `confirmed_working_qty − cum_child_fill_qty` |
| `cancel_requested_flag` | bool | True from the moment cancel is sent |
| `submit_ts` | datetime | Time of placement |
| `working_ts` | datetime? | Time of WORKING acknowledgement |
| `cancel_request_ts` | datetime? | Time cancel was sent |
| `terminal_ts` | datetime? | Time of TERMINAL transition |

### State Transitions

```
SUBMITTED ──[ack/working]──► WORKING ──[cancel_requested]──► CANCEL_REQUESTED ──[cancel_confirmed]──► TERMINAL(cancelled)
                │                    │                                          │
                │              [fill partial]                             [fill partial]
                │              [fill terminal]                            [fill terminal]
                │                    │                                          │
                └────────────────────┴──────────────────────────────────────────► TERMINAL(filled|rejected)
```

**Rules:**
- TERMINAL is idempotent: duplicate terminal callbacks on same cl_id are silently ignored
- `cancel_request_ts` is set the moment `td_cancel_order` is called, not on confirmation
- A child order can receive a partial fill after cancel request (race condition); this is handled by updating `cum_child_fill_qty` without releasing cancel-pending prematurely

---

## 3. Extended State Dict (v1.2)

The `StateBuilder.build()` output dict is extended with new field groups.

### 3a. Existing Fields (unchanged from v1.1)

Parent order state: `side`, `target_qty`, `filled_qty`, `active_pending_qty`, `remaining_qty`, `elapsed_sec`, `remaining_sec`, `time_ratio`, `completion_ratio`, `schedule_gap_qty`, `schedule_gap_ratio`, `remaining_rate`

Order book: `bid1_price` through `bid5_price`, `ask1_price` through `ask5_price`, `bid1_size` through `bid5_size`, `ask1_size` through `ask5_size`, `mid`, `spread`, `spread_bp`, `microprice`, `imb_l1`, `imb_l3`, `imb_l5`, `same_depth_1`, `opp_depth_1`, `same_depth_5`, `opp_depth_5`

Trade-flow (existing): `ret_1s`, `ret_3s`, `ret_5s`, `ret_10s`, `vol_10s`, `vol_30s`, `trade_volume_3s`, `trade_volume_10s`, `signed_trade_imb_3s`, `signed_trade_imb_10s`

Intraday: `minute_of_day`, `is_open_first_30m`, `is_close_last_30m`, `is_after_lunch_first_15m`, `distance_to_end_sec`, `distance_to_close_sec`

### 3b. New Fields: Ledger Summary

| Field | Type | Description |
|-------|------|-------------|
| `cum_filled_qty` | int | From ledger (replaces `filled_qty` in log) |
| `live_working_qty` | int | From ledger |
| `cancel_pending_qty` | int | From ledger |
| `available_to_send_qty` | int | From ledger |

### 3c. New Fields: Extended Trade-Flow

| Field | Type | Description |
|-------|------|-------------|
| `trade_count_3s` | int | Number of trades in last 3s |
| `trade_count_5s` | int | Number of trades in last 5s |
| `signed_trade_imb_1s` | float | Signed trade imbalance in last 1s |
| `signed_trade_imb_5s` | float | Signed trade imbalance in last 5s |
| `avg_trade_price_dev_mid_3s` | float | Avg (trade_price − mid) / mid × 10000 over 3s (bp) |

### 3d. New Fields: Order-Flow (StepOrder, minimum subset)

| Field | Type | Description |
|-------|------|-------------|
| `add_buy_volume_3s` | int | Buy order add volume in last 3s (from StepOrder) |
| `add_sell_volume_3s` | int | Sell order add volume in last 3s |
| `cancel_buy_volume_3s` | int | Buy order cancel volume in last 3s |
| `cancel_sell_volume_3s` | int | Sell order cancel volume in last 3s |
| `cancel_to_add_ratio_3s` | float | `(cancel_buy + cancel_sell) / (add_buy + add_sell + ε)` |

### 3e. New Fields: Resting Order State (only when active resting order exists)

| Field | Type | Description |
|-------|------|-------------|
| `active_order_exists` | int | 1 if at least one WORKING or CANCEL_REQUESTED child order |
| `active_order_age_sec` | float | Seconds since active child order was submitted |
| `active_order_price` | float | Price of active child order (yuan) |
| `active_order_qty` | int | Original quantity of active child order |
| `active_order_remaining_qty` | int | Unfilled quantity of active child order |
| `active_partial_fill_ratio` | float | `cum_child_fill_qty / requested_qty` |
| `active_order_price_offset_ticks` | float | `(active_price − bid1) / tick_size` for buy (negative = passive) |
| `is_still_best` | int | 1 if active order price == current bid1 (buy) or ask1 (sell) |
| `levels_behind_best` | int | Number of ticks behind best (0 if still best) |
| `time_since_last_fill_sec` | float | Seconds since last partial fill on this order (or age if no fill) |
| `working_qty_ratio_to_parent` | float | `active_order_remaining_qty / target_qty` |
| `working_qty_ratio_to_depth1` | float | `active_order_remaining_qty / (opp_depth_1 + ε)` |

### 3f. New Fields: Regime

| Field | Type | Description |
|-------|------|-------------|
| `tail_window_flag` | int | 1 if in tail phase (now >= window_end − tail_seconds) |
| `pre_lunch_flag` | int | 1 if 11:00–11:30 |
| `post_lunch_flag` | int | 1 if 13:00–13:15 |
| `microprice_minus_mid_bp` | float | `(microprice − mid) / mid × 10000` |

---

## 4. Unified Action Space (v1.2)

### Action Dataclass (extended)

The existing `Action` dataclass is extended:

| Field | Type | New? | Description |
|-------|------|------|-------------|
| `action_type` | str | No | Action type constant (see below) |
| `order_price` | float | No | Limit price; 0.0 for WAIT/KEEP/CANCEL |
| `order_qty` | int | No | Quantity to place; 0 for WAIT/KEEP/CANCEL |
| `price_minus_bid1_ticks` | float | No | Price offset from bid1 |
| `price_minus_ask1_ticks` | float | No | Price offset from ask1 |
| `wait_horizon_sec` | int | No | Expected fill horizon |
| `cancel_target_cl_id` | str? | **Yes** | cl_id of child order to cancel; None for non-cancel actions |

### Action Type Constants

**No resting order active:**

| Constant | Description |
|----------|-------------|
| `WAIT` | No action |
| `PLACE_PASSIVE_BEST` | Limit at best bid/ask |
| `PLACE_PASSIVE_IMPROVE` | Limit one tick inside best |
| `PLACE_AGGRESSIVE_CROSS` | Limit crossing the spread |

**Resting order active:**

| Constant | Description |
|----------|-------------|
| `WAIT` | No action (keep timing) |
| `KEEP_EXISTING` | No API call; explicitly validate current order is still optimal |
| `CANCEL_EXISTING` | Cancel the resting order; no replacement |
| `CANCEL_AND_REPRICE_PASSIVE` | Cancel, then re-place at best bid/ask |
| `CANCEL_AND_CROSS` | Cancel, then re-place crossing the spread |

---

## 5. Training Datasets (v1.2)

### 5a. `new_order_fill_v2` (enhancement of v1.1 Fill dataset)

**One row per real historical child order at its submission timestamp.**

**Key columns:**

| Group | Columns |
|-------|---------|
| Identity | `trade_date`, `symbol`, `parent_order_id`, `child_order_id` |
| State (v1.2 full state dict) | All fields from §3a–3f at submission time |
| Action features | `action_type`, `price_offset_ticks`, `order_qty`, `wait_horizon_sec` |
| Labels | `fill_prob_5s`, `fill_ratio_5s`, `fill_qty_5s`, `fill_qty_10s`, `marketable_fill_proxy_1s`, `marketable_fill_proxy_3s` |

**Split**: chronological by `trade_date`. Labels computed using data strictly after submission timestamp.

### 5b. `resting_order_keep_value` (new)

**One row per sampled observation during a real child order's lifetime.**

**Key columns:**

| Group | Columns |
|-------|---------|
| Identity | `trade_date`, `symbol`, `parent_order_id`, `child_order_id`, `observation_ts` |
| State (v1.2 full state dict at observation time) | All fields from §3a–3f |
| Resting order state | All fields from §3e at observation time |
| Labels | `keep_fill_prob_3s`, `keep_fill_qty_3s`, `keep_fill_prob_5s`, `keep_fill_qty_5s` |

**Sampling**: Every 2 seconds from `submit_ts` to `terminal_ts`, plus event-triggered on `is_still_best` change. Labels computed using data strictly after `observation_ts`.

**Split**: chronological by `trade_date`.

### 5c. `toxicity_drift_v2` (enhancement of v1.1 Drift dataset)

**One row per decision point in a parent order's execution window.**

**Key columns:**

| Group | Columns |
|-------|---------|
| Identity | `trade_date`, `symbol`, `parent_order_id`, `decision_ts` |
| State (v1.2 full state dict) | All fields from §3a–3f |
| Labels | `signed_microprice_drift_5s_bp`, `adverse_selection_bp`, `signed_mid_drift_5s_bp`, `signed_mid_drift_10s_bp` |

**Sampling**: Every 3 seconds (matching existing Drift dataset cadence) plus event-triggered on `signed_trade_imb_3s` threshold crossing. Labels computed using data strictly after `decision_ts`.

**Split**: chronological by `trade_date`.

---

## 6. Decision Log Entry (v1.2)

Each entry is a JSONL line written per decision cycle.

```jsonl
{
  "ts": "2025-12-19T09:33:00.000",
  "trade_date": "20251219",
  "symbol": "SH.600000",
  "parent_order_id": "SH.600000_1_09:30:00",
  "ledger": {
    "target_qty": 10000,
    "cum_filled_qty": 3000,
    "live_working_qty": 1000,
    "cancel_pending_qty": 0,
    "available_to_send_qty": 6000
  },
  "state_summary": {
    "completion_ratio": 0.30,
    "schedule_gap_ratio": -0.05,
    "time_ratio": 0.35,
    "spread_bp": 4.2,
    "imb_l1": 0.12,
    "signed_trade_imb_3s": 0.65,
    "is_still_best": 1,
    "active_order_age_sec": 12.5,
    "tail_window_flag": 0
  },
  "candidate_actions": [
    {
      "action": "KEEP_EXISTING",
      "fill_hat": 280.5,
      "keep_fill_hat": 180.2,
      "toxicity_hat": 0.12,
      "total_score": 1.452,
      "blocked": false,
      "block_reason": null
    },
    {
      "action": "CANCEL_AND_REPRICE_PASSIVE",
      "fill_hat": 310.0,
      "keep_fill_hat": null,
      "toxicity_hat": 0.12,
      "total_score": 1.389,
      "blocked": false,
      "block_reason": null
    },
    {
      "action": "CANCEL_EXISTING",
      "fill_hat": 0,
      "keep_fill_hat": null,
      "toxicity_hat": 0.12,
      "total_score": 0.820,
      "blocked": false,
      "block_reason": null
    },
    {
      "action": "WAIT",
      "fill_hat": 0,
      "keep_fill_hat": null,
      "toxicity_hat": 0.12,
      "total_score": 0.100,
      "blocked": false,
      "block_reason": null
    }
  ],
  "blocked_actions": ["CANCEL_AND_CROSS"],
  "block_reasons": {"CANCEL_AND_CROSS": "cancel_pending_qty > 0"},
  "pred_fill": 310.0,
  "pred_keep_fill": 180.2,
  "pred_toxicity": 0.12,
  "chosen_action": "KEEP_EXISTING",
  "chosen_qty": 1000,
  "chosen_price": 12.34
}
```

---

## 7. Model Contracts

### 7a. `NewOrderFillModel` (retrained on v1.2 features)

- **Input**: v1.2 state dict + action features (action_type, price_offset_ticks, order_qty)
- **Output**: `{'fill_prob_5s': float, 'fill_ratio_5s': float, 'expected_fill_qty_5s': float}`
- **Backward compatibility**: same interface as v1.1 `FillModel`; model file path updated to `models/fill_model_v1.2.pkl`

### 7b. `RestingOrderKeepModel` (new)

- **Input**: v1.2 state dict including resting order features (§3e)
- **Output**: `{'keep_fill_prob_5s': float, 'keep_fill_qty_5s': float, 'keep_fill_prob_3s': float, 'keep_fill_qty_3s': float}`
- **When called**: Only when `active_order_exists = 1`; scorer passes resting-order state augmented full state dict
- **File**: `models/resting_keep_model_v1.2.pkl`

### 7c. `ToxicityModel` (new)

- **Input**: v1.2 state dict (market event features + regime)
- **Output**: `{'signed_microprice_drift_5s_bp': float, 'adverse_selection_bp': float}`
- **When called**: Every decision cycle (both no-resting and resting cases)
- **File**: `models/toxicity_model_v1.2.pkl`
