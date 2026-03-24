# Internal Interface Contracts: Adaptive TWAP v1 (Pulse)

**Branch**: `003-adaptive-twap-v1` | **Date**: 2026-03-24

These contracts define the Python module interfaces that each new component must expose. They are the integration seams between `twap_strategy.py` and the adaptive modules.

---

## Contract 1: `features/state_builder.py` — `StateBuilder`

```python
class StateBuilder:
    def build(
        self,
        po: ParentOrder,
        now: datetime,
        latest_tick: dict,              # symbol → tick_dict (see format below)
        active_pending_qty: int,
        recent_trades: list[dict],      # list of trade dicts in rolling window
        trading_date: datetime,
    ) -> dict | None:
        """
        Returns a state dict (see data-model.md §1) or None if tick unavailable.
        Must use only data from t <= now.
        All float fields are in natural units (yuan, shares, bp).
        """
```

**tick_dict format** (uniform for both online and offline paths):
```python
{
    'bid_price': [float/int, ...],   # 10 levels, raw ×10000 units (yuan × 10000)
    'ask_price': [float/int, ...],   # 10 levels, raw ×10000 units
    'bid_vol':   [int, ...],         # 10 levels, shares
    'ask_vol':   [int, ...],         # 10 levels, shares
}
```
- **Online path** (engine `on_security_tick` callback): engine stores `bid_price`/`ask_price` as raw ×10000 integer values (e.g. 105000 for 10.50 yuan). Pass `dict(tick_data)` directly — no conversion needed.
- **Offline path** (HDB SecurityTick numpy row): HDB `bid_price`/`ask_price` fields are also raw uint32 ×10000. Pass `row['bid_price'].tolist()` directly — no pre-division.

StateBuilder internally divides all `bid_price`/`ask_price` values by 10000 to get yuan. This is uniform across both paths.

**recent_trades item format**:
```python
{'trade_time': datetime, 'price': float,  # yuan
 'volume': int,                           # shares
 'direction': int}                        # +1=buy, -1=sell, 0=neutral
```

**Invariants**:
- Returns `None` if `bid1 <= 0` or `ask1 <= 0` in latest_tick
- All rolling-window features computed over `[now - window, now)`
- `side_sign` embedded in signed fields relative to `po.side`
- StateBuilder does NOT import `hdb` — it is data-source-agnostic; callers handle conversion

---

## Contract 2: `strategy/action_generator.py` — `ActionGenerator`

```python
class ActionGenerator:
    def generate(
        self,
        state: dict,
        po: ParentOrder,
        shortfall: int,             # rounded to lot
        config: dict,               # adaptive config sub-dict
    ) -> list[Action]:
        """
        Returns up to 4 Action objects (see data-model.md §2).
        Returns [] if shortfall == 0 or state is None.
        child_qty is the same across all actions.
        """
```

**Action dataclass**:
```python
@dataclass
class Action:
    action_type: str                # PASSIVE_BEST | PASSIVE_IMPROVE | AGGRESSIVE_CROSS | AGGRESSIVE_PLUS
    order_price: float              # limit price (yuan)
    order_qty: int                  # shares, rounded to lot
    price_minus_bid1_ticks: float
    price_minus_ask1_ticks: float
    wait_horizon_sec: int = 5
```

---

## Contract 3: `models/fill_model.py` — `FillModel`

```python
class FillModel:
    def __init__(self, model_path: str): ...

    def predict_batch(
        self,
        states: list[dict],
        actions: list[Action],
    ) -> list[dict]:
        """
        Returns list of dicts, one per (state, action) pair:
        {
            "fill_prob_5s": float,       # P(fill > 0 within 5s)
            "fill_ratio_5s": float,      # expected fill ratio [0,1]
            "expected_fill_qty_5s": float,  # = prob * ratio * action.order_qty
        }
        On load failure: returns dicts with all zeros (graceful degradation).
        """

    @property
    def is_loaded(self) -> bool: ...
```

---

## Contract 4: `models/drift_model.py` — `DriftModel`

```python
class DriftModel:
    def __init__(self, model_path: str): ...

    def predict_batch(
        self,
        states: list[dict],
    ) -> list[float]:
        """
        Returns signed_drift_10s_bp per state (float).
        Positive = adverse drift (price moving against parent order direction).
        On load failure: returns [0.0] * len(states).
        """

    @property
    def is_loaded(self) -> bool: ...
```

---

## Contract 5: `strategy/action_scorer.py` — `ActionScorer`

```python
class ActionScorer:
    def __init__(self, config: dict, fill_model: FillModel, drift_model: DriftModel): ...

    def score_and_select_batch(
        self,
        orders: list[tuple[str, ParentOrder, dict, list[Action]]],
        # each tuple: (oid, po, state, candidate_actions)
    ) -> list[tuple[str, Action | None, dict]]:
        """
        Batch scoring across all parent orders needing decisions.
        Returns list of (oid, chosen_action_or_None, score_details).
        chosen_action is None if all actions blocked or candidates empty.
        Emits decision log entries internally.
        """
```

**Score formula** (per action `a`):
```
urgency_score = w_u * urgency + w_l * schedule_lag + w_t * tail_proximity
fill_value(a) = expected_fill_qty_5s(a) / child_qty * (1 + gamma_u * urgency_score)
cost_bp(a)   = formula_cost_bp(a, state, config)
adverse(a)   = max(0, drift_hat - theta) * aggr_mult(a)
score(a)     = w_fill * fill_value(a) - w_cost * cost_bp(a) - w_drift * adverse(a)

Hard blocks:
  if urgency_score < low_threshold: block AGGRESSIVE_PLUS
  if urgency_score > high_threshold: block PASSIVE_BEST
```

---

## Contract 6: `twap_strategy.py` modifications

Only `_process_twap_slot` changes. New skeleton:

```python
def _process_twap_slot(self, oid, po, now):
    cancels = self._collect_stale_cancels(...)   # unchanged

    # ... compute shortfall (unchanged) ...

    if not self._adaptive or shortfall < lot:
        # Original TWAP mid-price order path
        price = self._get_mid(po.symbol, po)
        if price is None:
            return cancels, None
        return cancels, self._prepare_child_order(oid, po, vol, price, now)

    # Adaptive path: state → candidates → score → select
    state = self._state_builder.build(po, now, self.latest_tick, ...)
    if state is None:
        # Fallback to mid
        price = self._get_mid(po.symbol, po)
        if price is None:
            return cancels, None
        return cancels, self._prepare_child_order(oid, po, vol, price, now)

    self._pending_decisions[oid] = (po, state, shortfall)
    return cancels, None   # actual order emitted in batch after all orders processed
```

And in `_execute_strategy`:
```python
# After per-order loop, batch-score and submit adaptive orders
if self._adaptive and self._pending_decisions:
    results = self._scorer.score_and_select_batch(...)
    for oid, action, _ in results:
        if action is not None:
            price_int = int(action.order_price * 10000)
            submissions.append(
                self._prepare_child_order(oid, po, action.order_qty, price_int, now)
            )
    self._pending_decisions.clear()
```
