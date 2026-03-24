# Data Model: Adaptive TWAP v1 (Pulse)

**Branch**: `003-adaptive-twap-v1` | **Date**: 2026-03-24

---

## 1. State Dict

Produced by `features/state_builder.py`. Shared between online inference and offline dataset construction.

### 1.1 Parent Order State

| Field | Type | Description |
|-------|------|-------------|
| `side` | int | 1 = buy, -1 = sell |
| `target_qty` | int | Total volume of parent order |
| `filled_qty` | int | Confirmed filled volume so far |
| `active_pending_qty` | int | Volume in active (unfilled) child orders |
| `remaining_qty` | int | `target_qty - filled_qty` |
| `elapsed_sec` | float | Trading seconds elapsed since `start_time` |
| `remaining_sec` | float | Trading seconds until `min(end_time, 14:57)` |
| `time_ratio` | float | `elapsed_sec / total_exec_sec` ∈ [0, 1] |
| `completion_ratio` | float | `filled_qty / target_qty` ∈ [0, 1] |
| `schedule_gap_qty` | int | `filled_qty + active_pending_qty - baseline_target_fill_qty(t)` |
| `schedule_gap_ratio` | float | `schedule_gap_qty / target_qty` |
| `remaining_rate` | float | `remaining_qty / max(remaining_sec, 1)` (shares/sec) |

### 1.2 Order Book State (from SecurityTick)

| Field | Type | Description |
|-------|------|-------------|
| `bid1_price` .. `bid5_price` | float | Bid prices (raw int × 10000 in engine; float in state) |
| `ask1_price` .. `ask5_price` | float | Ask prices |
| `bid1_size` .. `bid5_size` | int | Bid sizes (shares) |
| `ask1_size` .. `ask5_size` | int | Ask sizes |
| `mid` | float | `(bid1 + ask1) / 2` |
| `spread` | float | `ask1 - bid1` (yuan) |
| `spread_bp` | float | `spread / mid * 10000` |
| `microprice` | float | `(ask1 * bid1_size + bid1 * ask1_size) / (bid1_size + ask1_size)` |
| `imb_l1` | float | `(bid1_size - ask1_size) / (bid1_size + ask1_size + ε)` |
| `imb_l3` | float | Level-3 imbalance |
| `imb_l5` | float | Level-5 imbalance |
| `same_depth_1` | int | Depth on same side as parent order, level 1 |
| `opp_depth_1` | int | Depth on opposite side, level 1 |
| `same_depth_5` | int | Same side depth, levels 1–5 sum |
| `opp_depth_5` | int | Opposite side depth, levels 1–5 sum |

### 1.3 Short-Term Market Features (rolling windows)

| Field | Type | Description |
|-------|------|-------------|
| `ret_1s` | float | Mid price return over last 1s (bp) |
| `ret_3s` | float | Mid price return over last 3s |
| `ret_5s` | float | Mid price return over last 5s |
| `ret_10s` | float | Mid price return over last 10s |
| `vol_10s` | float | Mid price realized volatility over last 10s |
| `vol_30s` | float | Realized volatility over last 30s |
| `trade_volume_3s` | int | Cumulative trade volume in last 3s |
| `trade_volume_10s` | int | Cumulative trade volume in last 10s |
| `signed_trade_imb_3s` | float | Signed trade imbalance (buy vol - sell vol) / total, last 3s |
| `signed_trade_imb_10s` | float | Signed trade imbalance last 10s |

### 1.4 Intraday Context

| Field | Type | Description |
|-------|------|-------------|
| `minute_of_day` | int | Minutes since 09:30 |
| `is_open_first_30m` | int | 1 if within first 30 min of market open |
| `is_close_last_30m` | int | 1 if within last 30 min before 15:00 |
| `is_after_lunch_first_15m` | int | 1 if within first 15 min after 13:00 |
| `distance_to_end_sec` | float | Seconds to `min(po.end_time, 14:57)` |
| `distance_to_close_sec` | float | Seconds to 15:00 |

---

## 2. Action

Produced by `strategy/action_generator.py`. One per candidate action.

| Field | Type | Description |
|-------|------|-------------|
| `action_type` | str | One of: `PASSIVE_BEST`, `PASSIVE_IMPROVE`, `AGGRESSIVE_CROSS`, `AGGRESSIVE_PLUS` |
| `order_price` | float | Limit price (yuan) |
| `order_qty` | int | Child order quantity (shares, rounded to lot) |
| `price_minus_bid1_ticks` | float | `(order_price - bid1) / tick_size` |
| `price_minus_ask1_ticks` | float | `(order_price - ask1) / tick_size` |
| `wait_horizon_sec` | int | Intended hold horizon (fixed at 5 for fill model input) |

Price computation per action type:
- PASSIVE_BEST (buy): `bid1`; (sell): `ask1`
- PASSIVE_IMPROVE (buy): `bid1 + tick`; (sell): `ask1 - tick`
- AGGRESSIVE_CROSS (buy): `ask1`; (sell): `bid1`
- AGGRESSIVE_PLUS (buy): `ask1 + tick`; (sell): `bid1 - tick`
where `tick = 0.01` yuan (100 raw units in engine)

---

## 3. FillDataset (training)

One row per real child order submission. Written to `training/datasets/fill_dataset_{date}.parquet`.

### Primary Keys

| Column | Type | Notes |
|--------|------|-------|
| `trade_date` | str | YYYYMMDD |
| `symbol` | str | |
| `parent_order_id` | str | |
| `child_order_id` | str | = `cl_id` from child_orders parquet |

### Feature Columns

All state fields from section 1 (prefixed as-is) + action fields from section 2.

### Label Columns

| Column | Type | Description |
|--------|------|-------------|
| `fill_qty_5s` | int | Actual filled quantity within 5s of submit |
| `fill_prob_5s` | int | 1 if `fill_qty_5s > 0`, else 0 |
| `fill_ratio_5s` | float | `fill_qty_5s / order_qty` ∈ [0, 1] |
| `is_aggressive` | int | 1 if `price >= ask1` (buy) or `price <= bid1` (sell) |

### Exclusion Rules

- Drop rows where `ask1 <= bid1` or either is 0
- Drop rows where tick data is stale by > 5s at submit time
- Drop rows where `order_qty <= 0`

---

## 4. DriftDataset (training)

One row per 3-second decision point within parent order windows. Written to `training/datasets/drift_dataset_{date}.parquet`.

### Primary Keys

| Column | Type | Notes |
|--------|------|-------|
| `trade_date` | str | |
| `symbol` | str | |
| `parent_order_id` | str | |
| `decision_time` | datetime | t0 — sampled every 3s within execution window |

### Feature Columns

All state fields from section 1 (no action columns — drift is state-only).

### Label Columns

| Column | Type | Description |
|--------|------|-------------|
| `mid_t0` | float | Mid price at t0 |
| `mid_t10` | float | Mid price at t0 + 10s |
| `signed_drift_10s_bp` | float | `side_sign * (mid_t10 - mid_t0) / mid_t0 * 10000` |

### Exclusion Rules

- Drop rows where `t0 + 10s` crosses lunch break (11:30–13:00)
- Drop rows where `t0 + 10s` exceeds parent order end time or 15:00
- Drop rows where tick coverage in [t0, t0+10s] has < 2 ticks (too sparse)

---

## 5. DecisionLog Record

Written to `results/v1.1/decision_log_{date}.jsonl` (one JSON object per line).

```json
{
  "ts": "2025-12-19T09:30:03.000",
  "trade_date": "20251219",
  "symbol": "SH.600000",
  "parent_order_id": "SH.600000_1_09:30:00",
  "state_summary": {
    "completion_ratio": 0.12,
    "schedule_gap_ratio": -0.05,
    "time_ratio": 0.08,
    "urgency_score": 0.31,
    "spread_bp": 5.2,
    "imb_l1": 0.22,
    "ret_10s": -1.1
  },
  "child_qty": 500,
  "candidates": [
    {
      "action": "PASSIVE_BEST",
      "order_price": 12.50,
      "fill_hat": 320,
      "drift_hat": 1.2,
      "cost_hat_bp": 2.6,
      "total_score": 0.87,
      "blocked": false
    },
    {
      "action": "PASSIVE_IMPROVE",
      "order_price": 12.51,
      "fill_hat": 420,
      "drift_hat": 1.2,
      "cost_hat_bp": 1.8,
      "total_score": 0.91,
      "blocked": false
    },
    {
      "action": "AGGRESSIVE_CROSS",
      "order_price": 12.53,
      "fill_hat": 490,
      "drift_hat": 1.2,
      "cost_hat_bp": 5.1,
      "total_score": 0.62,
      "blocked": false
    },
    {
      "action": "AGGRESSIVE_PLUS",
      "order_price": 12.54,
      "fill_hat": 498,
      "drift_hat": 1.2,
      "cost_hat_bp": 6.8,
      "total_score": 0.45,
      "blocked": true
    }
  ],
  "chosen_action": "PASSIVE_IMPROVE",
  "chosen_price": 12.51
}
```

---

## 6. Model File Formats

### `models/fill_model_v1.1.pkl`

Joblib-serialized dict:
```python
{
    "classifier": XGBClassifier,    # predicts fill_prob_5s
    "regressor":  XGBRegressor,     # predicts fill_ratio_5s
    "feature_columns": List[str],   # ordered column names for inference
    "version": "v1.1",
    "trained_date": "2026-03-24"
}
```

### `models/drift_model_v1.1.pkl`

Joblib-serialized dict:
```python
{
    "regressor": XGBRegressor,      # predicts signed_drift_10s_bp
    "feature_columns": List[str],
    "version": "v1.1",
    "trained_date": "2026-03-24"
}
```

---

## 7. Config: Adaptive Section in strategy.yaml

See `research.md` R-012 for the full YAML block. Key validated fields:

| Field | Type | Default | Constraint |
|-------|------|---------|------------|
| `adaptive.enabled` | bool | false | — |
| `adaptive.fill_model_path` | str | models/fill_model_v1.1.pkl | file must exist when adaptive=true |
| `adaptive.drift_model_path` | str | models/drift_model_v1.1.pkl | file must exist when adaptive=true |
| `adaptive.fill_horizon_sec` | int | 5 | > 0 |
| `adaptive.drift_horizon_sec` | int | 10 | > 0 |
| `adaptive.urgency_low_threshold` | float | 0.2 | ≤ high_threshold |
| `adaptive.urgency_high_threshold` | float | 1.5 | ≥ low_threshold |
| `adaptive.w_fill` | float | 1.2 | > 0 |
| `adaptive.w_cost` | float | 0.8 | ≥ 0 |
| `adaptive.w_drift` | float | 0.6 | ≥ 0 |
