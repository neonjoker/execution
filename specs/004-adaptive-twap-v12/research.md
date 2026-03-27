# Research: Adaptive TWAP v1.2 (Ledger)

**Branch**: `004-adaptive-twap-v12`
**Date**: 2026-03-25
**Phase**: 0 — Research & Unknowns Resolution

---

## 1. Existing v1.1 Inventory Accounting — Root Cause of Overfill

### Findings

The v1.1 overfill (100.4%) stems from how `_active_pending_volume(oid)` is computed in `twap_strategy.py`:

```python
def _active_pending_volume(self, oid: str) -> int:
    total = 0
    for cl_id in list(self.active_pending_by_parent.get(oid, set())):
        info = self.pending_orders.get(cl_id)
        if info and info.get('active', True):
            filled = self.pending_filled.get(cl_id, 0)
            total += max(0, info['volume'] - filled)
    return total
```

This function returns the working volume in `active_pending_by_parent`. However, when a cancel is sent (`td_cancel_order` is called), the order remains in `active_pending_by_parent` with `active=True` until the cancel confirmation arrives. The issue is the **schedule_gap_ratio** calculation:

```python
schedule_gap_qty = int(filled_qty + active_pending_qty - baseline_target)
```

This correctly counts working volume as "occupied". However, the `_shortfall` calculation for new order quantity in the TWAP baseline path appears to use `remaining_qty = target_qty - filled_qty`, which does **not** subtract working volume before computing how much to send. When a cancel is in flight and an aggressive tail order is placed, quantities can be double-counted.

The fix requires a strict `available_to_send_qty` that subtracts **both** `live_working_qty` and `cancel_pending_qty` from `target_qty - cum_filled_qty`, ensuring the formula is always:

```
available_to_send = max(0, target_qty - cum_filled_qty - live_working_qty - cancel_pending_qty)
```

### Decision

**Introduce `InventoryLedger` as a separate class** (`execution/inventory_ledger.py`) that is the single source of truth for all five quantities. The `TwapStrategy` class receives a ledger instance per parent order and queries it before any order placement. This is preferred over patching the existing arithmetic because:
1. It is explicitly auditable and testable in isolation.
2. It provides the structured cancel-pending tracking that the current code lacks.
3. The safety check before submission becomes a one-liner: `ledger.available_to_send_qty >= lot_size`.

---

## 2. Order State Machine — What States to Track

### Findings

Current v1.1 child order lifecycle in `pending_orders`:
- Created on `td_order` call → `active=True`
- Fill confirmed in `on_order_trade` → `pending_filled[cl_id] += fill_qty`; removed from `active_pending_by_parent` when fully filled
- Cancel confirmed in `on_cancel` (implied by `active=False` or removal) → removed from tracking

The key missing transition: **cancel-requested but not yet confirmed**. Currently, a cancel request does not change any flag in `pending_orders` until the exchange confirmation arrives. If the timer fires again before confirmation, `_active_pending_volume` still counts the cancel-pending quantity as working, which prevents double-sending in the current code — but the shortfall calculation in the tail phase may bypass this check.

### Decision

**Introduce `OrderStateMachine`** with explicit states per child order:

```
SUBMITTED → WORKING → CANCEL_REQUESTED → TERMINAL (filled|cancelled|rejected)
```

The state machine enforces:
- `SUBMITTED` → `WORKING` on order acknowledgement (or immediately on send if no ack callback)
- `WORKING` → `CANCEL_REQUESTED` on `td_cancel_order` call (not on confirmation)
- `CANCEL_REQUESTED` → `TERMINAL(cancelled)` on cancel confirmation
- `WORKING` or `CANCEL_REQUESTED` → `TERMINAL(filled)` on full fill confirmation
- Terminal state is idempotent (duplicate terminal events are silently ignored after first transition)

The `InventoryLedger` consults the `OrderStateMachine` state to determine whether to count a child order's remaining quantity as `live_working_qty` or `cancel_pending_qty`.

---

## 3. Event-Aware State — Which New Data Streams to Add

### Findings

The existing `StateBuilder` consumes:
- `SecurityTick` (order book snapshot via `latest_tick` dict)
- `StepTrade` events (already buffered in `_trade_buffer` per symbol, 30-second rolling deque)

**Not yet consumed** by `StateBuilder`:
- `StepOrder` (new order submissions and cancels) — available in HDB as `SHStepOrder` / `SZStepOrder`
- Resting order lifecycle features (age, price position, partial fill progress)

The current `on_timer` callback in `twap_strategy.py` already maintains `_trade_buffer` using `StepTrade` events delivered via `on_order_trade`. However, `StepOrder` (the market-wide order flow) is not subscribed and not buffered.

### Decision on Minimum Event-Stream Additions for v1.2

**Include in v1.2:**
1. **Trade-flow rolling features** (already partially present): extend to include `signed_trade_imbalance_1s/3s/5s`, `trade_count_3s/5s`, `avg_trade_price_dev_mid_3s`. Online: `on_t2t_tick` type==49 events (excluding SZ trade_flag=='4'). Offline: `SHStepTrade`/`SZStepTrade` (excluding SZ trade_flag=='4' rows).
2. **Order-flow and cancel-flow rolling features**: `add_buy_volume_3s`, `add_sell_volume_3s`, `cancel_buy_volume_3s`, `cancel_sell_volume_3s` — minimum set for toxicity and keep-value models. Online: `on_t2t_tick` type==48 for adds (SH ord_type='A'; SZ all type==48); for cancels: SH type==48 ord_type='D', SZ type==49 trade_flag='4'. Offline: `SHStepOrder`/`SZStepOrder` for adds; SH cancels from `SHStepOrder` ord_type='D', SZ cancels from `SZStepTrade` trade_flag=='4'.
3. **Resting order features**: computed at decision time from `OrderStateMachine` state — no new HDB stream needed, purely from strategy's own order tracking.

**Critical invariant**: The `on_t2t_tick` callback (not `on_market_data`, which does not exist) is the single entry point for all t2t events. The `type` field in `tick_data` (`int 48` = 逐笔委托, `int 49` = 逐笔成交) is the authoritative discriminator. The offline dataset builders must mirror this exact routing logic — feature values must be identical between training and inference for any given market event.

**Defer to v1.3:**
- Full 5-window (1s/3s/5s/10s/30s) order-flow features — large schema change.
- `cancel_to_add_ratio` across all windows.
- Event-triggered decision points (fully event-driven architecture).

### Rationale

The minimum set is sufficient to train `RestingOrderKeepModel` (uses resting order features) and `ToxicityModel` (uses trade imbalance + order flow). Full 5-window StepOrder features add significant offline data construction complexity and are not required for v1.2 behaviour validation.

---

## 4. Action Space — How to Integrate Keep/Cancel/Reprice Without Rewriting ActionGenerator

### Findings

Current `ActionGenerator.generate()` always returns a list of 4 `Action` objects (or empty if shortfall=0). All actions are new-order placements.

### Decision

**Extend `ActionGenerator` with a new `generate_with_resting()` method** rather than modifying the existing `generate()`. This preserves the v1.1 path for the no-resting-order case and adds the keep/cancel/reprice path alongside it. The `ActionType` class is extended with new constants.

New action types:
- `WAIT` — no-op, always available as lowest-priority fallback
- `KEEP_EXISTING` — no API call, returns None as the chosen order
- `CANCEL_EXISTING` — calls `td_cancel_order` on the active child order
- `CANCEL_AND_REPRICE_PASSIVE` — cancel then re-place at `bid1` (buy) or `ask1` (sell)
- `CANCEL_AND_CROSS` — cancel then re-place crossing the spread

The `Action` dataclass is extended with an optional `cancel_target_cl_id` field to identify which child order to cancel.

The `TwapStrategy.on_timer` adaptive path dispatches to `generate_with_resting()` when `len(active_pending_by_parent[oid]) > 0`, and to the existing `generate()` when there are no active children.

---

## 5. Resting Order Keep Model — Training Data Strategy

### Findings

The `resting_order_keep_value` dataset requires sampling observation points from real child order lifetimes. The v1.1 `build_fill_dataset.py` already reads child order records from HDB or decision logs and matches them to `StepTrade` for fill labels. The same pattern applies here, but:
- Sample period: from `submit_ts` to `terminal_ts` of each real child order
- Sampling frequency: every 2 seconds + event-triggered on best-quote change
- Labels: look forward 3s and 5s from observation point to compute realized fill qty if order is kept

**Key issue**: The dataset builder needs to know the order's price at each observation time and compare it against the rolling bid1/ask1 to compute `is_still_best` and `levels_behind_best`. This requires tick data per symbol per date, which is already read in `build_fill_dataset.py`.

### Decision

The `resting_order_keep_value` builder reuses the same per-symbol HDB read pattern as `build_fill_dataset.py`. The builder:
1. Reads all child orders for the date from the decision log or a separate order log.
2. Reads `SecurityTick` for each symbol once.
3. For each child order, samples observation points across its lifetime.
4. At each observation point: joins tick data, computes resting-order state features, looks forward for label.

---

## 6. Toxicity Model — Label Definition and Zero-Drift Problem

### Findings

v1.1 `build_drift_dataset.py` uses `signed_drift_10s_bp` (signed mid-price return over 10 seconds) as the label. The audit found that this label has a high proportion of near-zero values because mid-price is sticky over 10 seconds for many liquid stocks.

### Decision

**Use `signed_microprice_drift_5s_bp`** as the primary label for the `ToxicityModel`. Microprice is more sensitive than mid-price because it incorporates bid/ask size imbalance. The 5-second horizon is more relevant to execution decisions than 10 seconds.

Additionally, define `adverse_selection_bp`:
- For buy orders: `((future_mid_5s - current_mid) / current_mid) * 10000` — positive values mean the price rose, which is adverse for a buyer who didn't fill.
- Labels are signed relative to the order side, so the model predicts "how bad is it to not fill right now".

Both labels can coexist in the dataset; the model is trained on `adverse_selection_bp` as primary.

---

## 7. Integration Order — Minimum Invasive Path

### Decision: Implementation Order

```
Step 1: InventoryLedger + OrderStateMachine (safety gate, no model changes)
Step 2: Extend StateBuilder with resting-order features + StepOrder trade-flow extensions
Step 3: Extend ActionGenerator/ActionScorer with unified action space
Step 4: Offline: build_resting_keep_dataset.py + build_toxicity_dataset_v2.py
Step 5: Train RestingOrderKeepModel + ToxicityModel
Step 6: Retrain NewOrderFillModel on extended feature set
Step 7: Wire new models into ActionScorer
Step 8: Full integration backtest + validation
```

Steps 1 and 3 are independently verifiable. Step 1 can be shipped and safety-validated before any model work begins. This matches the spec's phased experiment plan.

---

## 8. Decisions Summary

| Topic | Decision | Rationale |
|-------|----------|-----------|
| Overfill fix | `InventoryLedger` class with explicit cancel-pending tracking | Auditable, testable in isolation, single source of truth |
| State machine | Explicit `SUBMITTED → WORKING → CANCEL_REQUESTED → TERMINAL` | Prevents duplicate terminal states, enables cancel-pending accounting |
| Event streams | Add StepOrder minimum subset (add/cancel buy/sell volume 3s window) for v1.2 | Sufficient for toxicity and keep-value models; full 5-window deferred |
| Resting features | Computed from OrderStateMachine state at decision time | No new HDB stream needed; uses existing order tracking |
| Action space | Extend ActionGenerator with `generate_with_resting()` method | Minimum invasive; preserves v1.1 path for no-resting-order case |
| Toxicity label | `adverse_selection_bp` (signed microprice drift 5s, side-adjusted) | Addresses zero-drift concentration; more execution-relevant than 10s mid |
| Keep-value dataset | Sample every 2s + event-triggered across real child order lifetimes | Reuses `build_fill_dataset.py` HDB read pattern |
| Cancel-reprice value | Approximated by combining 3 model outputs (deferred as standalone) | Reduces scope; explicitly documented as v1.3 item |
