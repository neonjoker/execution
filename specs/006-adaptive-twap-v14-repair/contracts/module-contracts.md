# Module Contracts: Adaptive TWAP v1.4 — Repair Loop Closure

**Branch**: `006-adaptive-twap-v14-repair` | **Date**: 2026-03-30

---

## Contract 1: StateBuilder.build() — Fill-Progress Input

**File**: `features/state_builder.py`
**Change type**: Modified signature (new optional parameter)

### v1.3 Signature
```
build(po, now, latest_tick, active_pending_qty, recent_trades, trading_date,
      ledger=None, state_machine=None, recent_orders=None) -> dict | None
```

### v1.4 Signature
```
build(po, now, latest_tick, active_pending_qty, recent_trades, trading_date,
      ledger=None, state_machine=None, recent_orders=None,
      recent_fill_qty_10s=0) -> dict | None
```

### Contract
- New parameter `recent_fill_qty_10s` defaults to `0` for backward compatibility.
- When `recent_fill_qty_10s > 0`, `recent_fill_progress_ratio` is computed as `recent_fill_qty_10s / max(required_rate_to_complete * 10.0, eps)`.
- When `recent_fill_qty_10s == 0` (default), `recent_fill_progress_ratio` uses `min(1.0, completion_ratio / max(time_ratio, eps))` as a schedule-based fallback rather than the hardcoded `1.0`.
- All other state dict fields remain unchanged.
- Model feature contracts are preserved: `recent_fill_qty_10s` and `recent_fill_progress_ratio` keys already exist in v1.3 state dicts.

---

## Contract 2: classify_execution_mode() — Components Output

**File**: `strategy/execution_mode.py`
**Change type**: Extended return dict

### v1.3 Return
```python
{
    "execution_mode": str,
    "repair_mode_reason": str,
    "pressure_score": float,
    "tail_risk_score": float,
    "late_stage_gate": int,
}
```

### v1.4 Return
```python
{
    "execution_mode": str,
    "repair_mode_reason": str,
    "pressure_score": float,
    "tail_risk_score": float,
    "late_stage_gate": int,
    "pressure_score_components": {          # NEW
        "lag_pressure": float,
        "rate_pressure": float,
        "stale_pressure": float,
        "progress_shortfall": float,
        "tail_pressure": float,
    },
}
```

### Contract
- All existing fields and semantics are preserved.
- `pressure_score_components` is always present (never None).
- Sum of component values equals `pressure_score` (within float precision).
- `progress_shortfall` is now non-zero when `recent_fill_progress_ratio < 1.0`.

---

## Contract 3: ActionScorer — Repair Prior Activation

**File**: `strategy/action_scorer.py`
**Change type**: Behavioral change (config-driven)

### v1.3 Behavior
- When `execution_mode == COMPLETION_REPAIR`, `institution_prior_bonus` is always `0.0` because config weights are `0.0`.

### v1.4 Behavior
- When `execution_mode == COMPLETION_REPAIR`, `institution_prior_bonus` uses non-zero weights from config:
  - `institution_prior_repair_weight` (default: 0.05)
  - `institution_size_prior_repair_weight` (default: 0.03)
  - `institution_top_action_repair_bonus` (default: 0.01)
- The computation logic in `_compute_institution_prior_bonus()` is unchanged; only the config values feeding it change.

### Contract
- No code change to `_compute_institution_prior_bonus()` itself — it already reads repair-mode weights correctly.
- The change is purely in `config/strategy.yaml` values.
- Institution prior MUST NOT bypass safety checks regardless of weight values.

---

## Contract 4: ActionScorer — Decision Log Entry

**File**: `strategy/action_scorer.py`
**Change type**: Extended log entry

### v1.4 Addition
- Decision log entries include `pressure_score_components` from the execution-mode output.
- All existing log fields are preserved.

---

## Contract 5: twap_strategy.py — Fill Tracker

**File**: `twap_strategy.py`
**Change type**: New internal component

### Interface
```python
# Internal to TwapStrategy class
_fill_tracker: dict[str, deque]  # parent_order_id -> deque of (timestamp, qty)

def _record_fill(self, parent_order_id: str, timestamp: float, qty: int) -> None
def _get_recent_fill_qty(self, parent_order_id: str, now: float, window_sec: float = 10.0) -> int
```

### Contract
- Called from `on_order_fill` callback when a child order fill is received.
- `_get_recent_fill_qty` returns the sum of fill quantities in `(now - window_sec, now]`.
- Entries older than `window_sec` are evicted on each call.
- Session break (11:30-13:00): All entries with `timestamp` in the morning session are evicted when `now` is in the afternoon session.
- The tracker is per-process; no cross-process state sharing.

---

## Contract 6: twap_strategy.py — Pending-Reprice Logging

**File**: `twap_strategy.py`
**Change type**: New log entries

### Contract
- When `_execute_action` queues a `CANCEL_AND_*` into `_pending_reprice`, emit a `pending_reprice_created` log entry.
- When `_process_twap_slot` successfully submits the re-place, emit a `pending_reprice_executed` log entry.
- When `_process_twap_slot` discards a pending reprice (qty < lot, cancel not confirmed after timeout, etc.), emit a `pending_reprice_dropped` log entry with reason.
- Log entries are written to the same decision-log JSONL file using the scorer's `_emit_log` method or a similar atomic-write path.
- Every `created` must have exactly one `executed` or `dropped` (validated by `validate_decision_log.py`).

---

## Contract 7: Config — Weight Changes

**File**: `config/strategy.yaml`
**Change type**: Value changes to existing keys

### Contract
- No new keys are added to `config/strategy.yaml`.
- No keys are removed.
- Model path keys (`fill_model_path`, `resting_keep_model_path`, `toxicity_model_path`, `institution_policy_model_path`) continue to reference v1.3 model files.
- `version` changes from `v1.3_stoploss` to `v1.4`.
- All weight changes are documented in `data-model.md` §5.

---

## Unchanged Contracts

The following modules and their contracts are explicitly unchanged in v1.4:

| Module | Contract | Reason |
|--------|----------|--------|
| `execution/inventory_ledger.py` | Ledger accounting | Safety layer, not touched |
| `execution/order_state_machine.py` | Order lifecycle | Safety layer, not touched |
| `execution/safety_checks.py` | Pre-submission checks | Safety layer, not touched |
| `strategy/action_generator.py` | Candidate generation | No changes needed |
| `strategy/reprice_trigger.py` | Trigger evaluation | No changes needed |
| `strategy/cross_trigger.py` | Trigger evaluation | No changes needed |
| `models/institution_policy_prior.py` | Model loading/inference | Model reuse, not touched |
| `run_backtest.py` | Multi-date runner | Infrastructure, not touched |
| `eval.py` | Evaluation metrics | Infrastructure, not touched |
| `generate_parent_orders.py` | Parent order generation | Infrastructure, not touched |
