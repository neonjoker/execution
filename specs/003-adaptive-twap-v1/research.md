# Research: Adaptive TWAP v1 (Pulse)

**Branch**: `003-adaptive-twap-v1` | **Date**: 2026-03-24

---

## R-001: HDB Data Access Pattern

**Decision**: Use the existing `hdb.md`-documented HDB API (`SecurityTick`, `SHStepTrade`/`SZStepTrade`). For dataset construction, query per-symbol per-date in one call, then fan out results to all parent orders on that symbol.

**Rationale**: The HDB layer is already integrated in the backtest engine; re-using the same API ensures offline feature construction matches the on_security_tick data that the live strategy receives. Single-query-per-symbol prevents redundant I/O when multiple parent orders share a symbol.

**Alternatives considered**:
- Reading tick data from parquet snapshots: rejected — no such snapshot exists; HDB is the authoritative source.
- Per-parent-order HDB queries: rejected — would re-query same symbol N times, O(N) cost.

---

## R-002: Child Orders Parquet Schema

**Decision**: Existing `results/v1.0/child_orders_20251219.parquet` has columns:
`cl_id, parent_order_id, symbol, side, volume, price, submit_time, fill_status, filled_volume, filled_turnover`

`fill_status` values: `filled`, `partial_cancel`, `cancelled`, `rejected`.

**Rationale**: `submit_time` + `price` + `volume` + `filled_volume` are sufficient to construct the Fill dataset. The `fill_status` column disambiguates complete fills from partial cancels.

**How this affects implementation**: `build_fill_dataset.py` reads this parquet as the base table, then joins HDB tick data using `submit_time` as the anchor.

---

## R-003: Action Type Labelling from Real Orders

**Decision**: Infer action type from the relationship between child order `price` and the bid1/ask1 at `submit_time`:
- Buy: `price <= bid1` → PASSIVE_BEST_OR_WORSE; `bid1 < price < ask1` → PASSIVE_IMPROVE; `price >= ask1` → AGGRESSIVE
- Sell: symmetric
- Collapse to `is_aggressive` binary label for dataset v1 (cleaner, less noise)
- Discard samples where `ask1 <= bid1` or either side is 0 (invalid tick)

**Rationale**: Real institutional child orders have no explicit aggression label. Price-vs-spread position is the standard market microstructure proxy for order aggressiveness.

**Alternatives considered**: Using `fill_status` alone as aggression proxy — rejected, since a passive order can fully fill quickly in liquid stocks.

---

## R-004: Feature Computation — No Future Leakage

**Decision**: At decision time `t0`, all features use only data from `(-∞, t0]`:
- Bid/ask prices/sizes: from the latest tick with `tick_time <= t0`
- Rolling price returns (ret_1s, ret_3s, etc.): mid price history up to `t0`
- Rolling volume (trade_volume_3s, etc.): StepTrade `trade_time < t0` in sliding window
- Labels use `[t0, t0 + τ]` data (5s for fill, 10s for drift) — strictly in the future

**Implementation guard**: Dataset builders will assert that no feature column timestamp exceeds `t0`, enforced via a post-build validation check.

---

## R-005: Fill Model Architecture

**Decision**: Two separate XGBoost models for the two fill targets:
- `FillClassifier`: `XGBClassifier` for `fill_prob_5s` (binary)
- `FillRegressor`: `XGBRegressor` for `fill_ratio_5s` (continuous [0,1])
- Combined: `expected_fill_qty_5s = fill_prob * fill_ratio * order_qty`
- Both saved together in a single joblib file as a tuple `(classifier, regressor)`

**Rationale**: XGBoost handles tabular non-linear features well; separate models allow calibration and importance analysis independently. Single joblib file simplifies deployment.

**Alternatives considered**: Single multi-output model — rejected, mixed loss (BCE + MSE) harder to calibrate. LightGBM — equally good, XGBoost chosen for consistency with existing codebase style.

---

## R-006: Drift Model Architecture

**Decision**: Single `XGBRegressor` predicting `signed_drift_10s_bp` (continuous).
- `side_sign = +1` for buy, `-1` for sell; label = `side_sign * (mid_{t+10s} - mid_t) / mid_t * 10000`
- Positive = adverse drift (price moving against the order)
- Online thresholding at action scoring time, not baked into the model

**Rationale**: Regression is more informative than 3-class classification for a continuous signal; online thresholding gives more control during tuning.

---

## R-007: Batch Inference in on_timer

**Decision**: In each `on_timer` call, collect all parent orders needing a decision, compute their states, build a batch DataFrame, call `model.predict(batch_df)` once per model, then assign predictions back per parent order.

**Rationale**: Eliminates N separate model.predict() calls (each with Python overhead). For 20 parent orders on 5 symbols, this saves ~19 redundant forward passes.

**Implementation**: `action_scorer.py` exposes `score_batch(states, actions_per_order)` which handles batching internally. `twap_strategy.py` calls this once per timer tick.

---

## R-008: Decision Log Format

**Decision**: JSON Lines (jsonl) format — one JSON object per line per slot per parent order. Fields:
```json
{
  "ts": "2025-12-19T09:30:03",
  "symbol": "SH.600000",
  "parent_order_id": "...",
  "state_summary": {"completion_ratio": 0.12, "urgency_score": 0.3, "spread_bp": 5.2},
  "candidates": [
    {"action": "PASSIVE_BEST", "fill_hat": 450, "drift_hat": 1.2, "cost_hat": 2.6, "score": 0.87, "blocked": false},
    {"action": "AGGRESSIVE_CROSS", "fill_hat": 890, "drift_hat": 1.2, "cost_hat": 5.1, "score": 0.62, "blocked": false}
  ],
  "chosen_action": "PASSIVE_BEST",
  "child_qty": 500
}
```
Written via a buffered file writer, flushed every 100 records or at strategy shutdown.

---

## R-009: Train/Valid/Test Date Split

**Decision**: Sort all available training dates in ascending order. Split:
- Train: first 70%
- Valid: next 15%
- Test: last 15%
No random shuffle. This prevents lookahead bias in temporal cross-validation.

**Rationale**: Standard for time-series financial ML. Using the last dates as test ensures evaluation on the most recent market regime.

---

## R-010: Adaptive Mode Fallback

**Decision**: `adaptive_mode` flag in `config/strategy.yaml` (default: `false`). When `true` but models fail to load, log a warning and proceed in baseline TWAP mode. The flag is read once at `__init__` time and cached as `self._adaptive`.

**When models are unavailable**: `FillModel.predict()` and `DriftModel.predict()` return deterministic fallback values (fill_hat=0, drift_hat=0) that cause the scorer to select PASSIVE_BEST — functionally equivalent to the baseline mid-price order.

---

## R-011: Polars vs pandas for Dataset Construction

**Decision**: Use `pandas` + `numpy` for all dataset construction. `polars` is listed as optional acceleration but not required for v1.1.

**Rationale**: The existing codebase uses pandas throughout. Adding polars as a hard dependency would require venv modification and testing. For the expected dataset size (< 500k rows), pandas is fast enough.

**Alternative**: If dataset construction proves to be too slow (> 30 min for a multi-date run), revisit polars for the inner join / rolling window steps.

---

## R-013: HDB SecurityTick Field Names — Alignment with hft_py Engine

**Decision**: Both HDB offline data and the engine's `on_security_tick` callback use `bid_vol` / `ask_vol` (not `bid_size` / `ask_size`). The `StateBuilder` must read these field names in both paths.

**Evidence**:
- `optimal_execution/example/utils/api_types.py`: `SecutiryTickData` type annotation declares `ask_vol: List[int]` and `bid_vol: List[int]`
- `optimal_execution/execution_strategy.py`: lines 666–667, 745–754, 1237–1238, 1296–1297, etc. all use `tick.get('bid_vol', ...)` and `tick.get('ask_vol', ...)`
- HDB SecurityTick numpy dtype: fields are `bid_vol` and `ask_vol` (uint32[10])

**Impact**: `features/state_builder.py` must call `tick.get('bid_vol', [])` not `tick.get('bid_size', [])`. This was a bug in the initial implementation that has been corrected.

---

## R-014: HDB StepTrade Field Names and Direction Encoding

**Decision**: StepTrade direction must be decoded differently for SH and SZ:

**SHStepTrade**:
- Direction: `bs_flag == 66` → buy initiative (direction=+1), `bs_flag == 83` → sell initiative (direction=-1), `bs_flag == 78` → neutral/cancelled (skip for direction, may still count volume)

**SZStepTrade**:
- Skip records with `exec_type == 67` (cancelled)
- Direction: `offer_appl_seq_num == 0` → buy initiative (+1); `bid_appl_seq_num == 0` → sell initiative (-1); else neutral (0)

**Rationale**: These encodings are standard L2 market data conventions. Correctly decoding direction is necessary for the `signed_trade_imb_Xs` features in StateBuilder.

---

## R-015: StateBuilder Dual-Path — No Source Parameter Needed

**Decision**: StateBuilder does not need an explicit `source='online'|'offline'` parameter. Both the engine callback and HDB SecurityTick numpy arrays provide `bid_price`/`ask_price` in raw ×10000 integer units. StateBuilder always divides by 10000 internally to get yuan. `bid_vol`/`ask_vol` are integer share counts in both paths — no conversion needed.

**Evidence**: `twap_strategy.py` line 388: `mid = int((bid1 + ask1) / 2)` — confirms prices stored as raw ×10000 integers. Line 408: `return ask1 + offset` where `offset = tail_tick_offset * 100` (1 tick = 100 in ×10000 units). HDB SecurityTick dtype: `bid_price uint32[10]` (×10000), confirmed.

**Online path**: Pass `dict(tick_data)` directly — `bid_price`/`ask_price` already in ×10000 raw units.
**Offline path**: Pass `row['bid_price'].tolist()` directly — HDB uint32 arrays, same ×10000 units.

**Rationale**: Identical field format across paths means StateBuilder needs no source-awareness. Callers pass the raw tick dict; StateBuilder handles the /10000 conversion once.

---

## R-016: Multi-Date Pipeline Execution Order

**Decision**: Full pipeline for each target date (sequential):
1. `python generate_parent_orders.py --date {date}` → `config/parent_orders_{date}.yaml`
2. Baseline backtest (adaptive.enabled: false) → `results/v1.0/child_orders_{date}.parquet`
3. `python training/build_fill_dataset.py --date {date}` → `training/datasets/fill_dataset_{date}.parquet`
4. `python training/build_drift_dataset.py --date {date}` → `training/datasets/drift_dataset_{date}.parquet`
5. After all dates: `python training/train_fill_model.py` + `python training/train_drift_model.py`
6. Set `adaptive.enabled: true` in config; run adaptive backtest
7. `python eval.py` + `python training/validate_decision_log.py --date {date}`

**Available dates**: 20251215–20251231 (13 trading days). Train on first 9, valid on 2, test on last 2.

---

## R-012: config/strategy.yaml — Adaptive Section

**Decision**: Add an `adaptive:` section to `config/strategy.yaml` with all tunable parameters. Example:

```yaml
adaptive:
  enabled: false                    # adaptive_mode switch

  # Model paths (relative to repo root)
  fill_model_path: models/fill_model_v1.1.pkl
  drift_model_path: models/drift_model_v1.1.pkl

  # Fill prediction
  fill_horizon_sec: 5

  # Drift prediction
  drift_horizon_sec: 10

  # Liquidity budget
  k_depth: 0.5
  k_flow: 0.15

  # Instant cost formula
  alpha_impact: 3.0
  c_passive: 0.2

  # Urgency formula weights
  w_urgency: 1.0
  w_schedule_lag: 1.0
  w_tail_proximity: 0.5

  # Scoring weights
  w_fill: 1.2
  w_cost: 0.8
  w_drift: 0.6
  gamma_urgency: 1.0

  # Hard constraints
  urgency_low_threshold: 0.2        # below this: block AGGRESSIVE_PLUS
  urgency_high_threshold: 1.5       # above this: block PASSIVE_BEST

  # aggr_mult per action type
  aggr_mult_passive_best: 0.6
  aggr_mult_passive_improve: 0.8
  aggr_mult_aggressive_cross: 1.0
  aggr_mult_aggressive_plus: 1.2

  # Decision log
  decision_log_enabled: true
  decision_log_flush_every: 100
```
