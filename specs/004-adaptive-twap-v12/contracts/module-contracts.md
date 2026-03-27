# Module Contracts: Adaptive TWAP v1.2 (Ledger)

**Branch**: `004-adaptive-twap-v12`
**Date**: 2026-03-25

These contracts define the public interfaces between modules. Implementation must satisfy all contracts before integration testing.

---

## Contract 1: `InventoryLedger`

**File**: `execution/inventory_ledger.py`

```python
class InventoryLedger:

    def __init__(self, parent_order_id: str, target_qty: int) -> None:
        """Initialize ledger for one parent order."""

    @property
    def available_to_send_qty(self) -> int:
        """max(0, target_qty − cum_filled_qty − live_working_qty − cancel_pending_qty)"""

    @property
    def completion_rate(self) -> float:
        """cum_filled_qty / target_qty"""

    def on_order_sent(self, cl_id: str, qty: int) -> None:
        """Call before td_order. Raises ValueError if qty > available_to_send_qty."""

    def on_order_working(self, cl_id: str, working_qty: int) -> None:
        """Call on order acknowledgement (SUBMITTED → WORKING)."""

    def on_cancel_requested(self, cl_id: str) -> None:
        """Call when td_cancel_order is sent. Moves remaining qty to cancel_pending."""

    def on_cancel_confirmed(self, cl_id: str, cancelled_qty: int) -> None:
        """Call on cancel confirmation. Releases cancelled_qty back to available."""

    def on_fill(self, cl_id: str, fill_qty: int) -> None:
        """Call on each fill callback. Reduces live_working or cancel_pending; increases cum_filled."""

    def on_order_rejected(self, cl_id: str, rejected_qty: int) -> None:
        """Call on rejection. Releases qty back to available."""

    def summary(self) -> dict:
        """Return dict with all five ledger fields for logging."""

    def assert_invariants(self) -> None:
        """Raise AssertionError if any accounting invariant is violated."""
```

**Key invariants enforced:**
- `on_order_sent` must raise `ValueError` (not silently allow) if `qty > available_to_send_qty`
- `on_cancel_requested` is idempotent after first call for same cl_id
- TERMINAL child orders are ignored on subsequent callbacks

---

## Contract 2: `OrderStateMachine`

**File**: `execution/order_state_machine.py`

```python
class ChildOrderState:
    SUBMITTED        = "SUBMITTED"
    WORKING          = "WORKING"
    CANCEL_REQUESTED = "CANCEL_REQUESTED"
    TERMINAL         = "TERMINAL"


class OrderStateMachine:

    def register(self, cl_id: str, parent_order_id: str, requested_qty: int,
                 submit_ts: datetime, order_price: float) -> None:
        """Register a new child order on placement."""

    def transition_to_working(self, cl_id: str, ts: datetime) -> None:
        """SUBMITTED → WORKING."""

    def request_cancel(self, cl_id: str, ts: datetime) -> None:
        """WORKING → CANCEL_REQUESTED."""

    def record_fill(self, cl_id: str, fill_qty: int, ts: datetime) -> bool:
        """Record a fill. Returns True if order reached TERMINAL state."""

    def confirm_cancel(self, cl_id: str, cancelled_qty: int, ts: datetime) -> None:
        """CANCEL_REQUESTED → TERMINAL(cancelled)."""

    def confirm_reject(self, cl_id: str, ts: datetime) -> None:
        """Any non-terminal state → TERMINAL(rejected)."""

    def get_state(self, cl_id: str) -> str:
        """Return current state string, or 'UNKNOWN' if not registered."""

    def get_order_info(self, cl_id: str) -> dict:
        """Return full order info dict for logging and feature computation."""

    def get_active_orders(self, parent_order_id: str) -> list[dict]:
        """Return list of order info dicts in WORKING or CANCEL_REQUESTED state."""

    def get_resting_order_features(self, parent_order_id: str,
                                    now: datetime, tick: dict) -> dict:
        """
        Compute resting-order feature dict (§3e of data-model.md).
        Returns dict with all active_order_* fields.
        Returns {'active_order_exists': 0} if no active orders.
        """
```

---

## Contract 3: `SafetyChecks`

**File**: `execution/safety_checks.py`

```python
class SafetyChecks:

    @staticmethod
    def filter_actions(
        candidate_actions: list,   # list[Action]
        ledger: InventoryLedger,
        state_machine: OrderStateMachine,
        parent_order_id: str,
        lot_size: int,
        risk_check_fail: bool = False,
        tail_window_flag: bool = False,
    ) -> tuple[list, dict]:
        """
        Filter candidate actions against safety constraints.

        Returns:
            (legal_actions, blocked_reasons)
            legal_actions: list[Action] — actions that passed all filters
            blocked_reasons: dict[action_type → reason_str] for blocked actions
        """

    @staticmethod
    def clip_order_qty(raw_qty: int, ledger: InventoryLedger, lot_size: int) -> int:
        """
        Clip child order quantity to available_to_send_qty, then round down to lot.
        Returns 0 if result < lot_size.
        """

    @staticmethod
    def pre_submission_check(qty: int, ledger: InventoryLedger, lot_size: int) -> bool:
        """
        Final check immediately before td_order is called.
        Returns True if safe to submit, False if must revert to WAIT.
        """
```

**Filter rules applied in order:**
1. If `risk_check_fail`: block all except WAIT
2. If `cancel_pending_qty > 0`: block all PLACE_* actions (avoid sending during cancel-in-flight)
3. If `available_to_send_qty < lot_size`: block all PLACE_* actions
4. If `completion_rate >= 1.0`: block all PLACE_* actions
5. If no active resting order: block KEEP_EXISTING, CANCEL_EXISTING, CANCEL_AND_REPRICE_PASSIVE, CANCEL_AND_CROSS
6. If active resting order exists: block PLACE_PASSIVE_BEST, PLACE_PASSIVE_IMPROVE, PLACE_AGGRESSIVE_CROSS

---

## Contract 4: `ActionGenerator` (extended v1.2)

**File**: `strategy/action_generator.py` (modified)

Existing `generate()` method preserved unchanged. New method added:

```python
def generate_unified(
    self,
    state: dict,
    po,
    ledger: InventoryLedger,
    state_machine: OrderStateMachine,
    config: dict,
) -> list[Action]:
    """
    Generate full candidate action set for the current decision cycle.

    If no active resting order:
        Returns WAIT + up to 3 PLACE_* actions (same as generate() but adds WAIT).
    If active resting order:
        Returns WAIT + KEEP_EXISTING + CANCEL_EXISTING + CANCEL_AND_REPRICE_PASSIVE + CANCEL_AND_CROSS.

    Quantities for PLACE_* and CANCEL_AND_* are clipped by SafetyChecks.clip_order_qty().
    Quantities for KEEP/CANCEL/WAIT are 0 (no order placed).
    """
```

The `Action` dataclass is extended with `cancel_target_cl_id: Optional[str] = None`.

---

## Contract 5: `ActionScorer` (extended v1.2)

**File**: `strategy/action_scorer.py` (modified)

Existing `score_and_select_batch()` signature extended:

```python
def score_and_select_batch(
    self,
    orders: list[tuple],
    # each tuple: (oid, po, state, candidate_actions, ledger_summary)
    now: Optional[datetime] = None,
) -> list[tuple]:
    """
    Extended to score KEEP_EXISTING using RestingOrderKeepModel.
    ToxicityModel is called once per order (state-only, not per action).
    NewOrderFillModel is called per (state, PLACE_* action) pair as before.

    Returns list of (oid, chosen_action_or_None, score_details).
    score_details now includes 'ledger_summary', 'pred_keep_fill', 'pred_toxicity'.
    """
```

**Scoring formula per action:**
- `PLACE_*`: `w_fill × fill_value − w_cost × cost_bp/100 − w_adverse × adverse_selection/100 − inventory_penalty`
- `KEEP_EXISTING`: `w_keep × keep_fill_value − w_adverse × adverse_selection/100 − churn_penalty`
- `CANCEL_EXISTING`: `−churn_penalty − cancel_cost` (negative score; chosen only if keep/place also negative)
- `CANCEL_AND_REPRICE_*`: scored as `PLACE_*` value of the repriced action minus `churn_penalty`
- `WAIT`: fixed score `wait_score` (configurable, default 0.0)

---

## Contract 6: `RestingOrderKeepModel`

**File**: `models/resting_keep_model.py`

```python
class RestingOrderKeepModel:

    def __init__(self, model_path: str) -> None:
        """Load model from .pkl file. Sets is_loaded = False if file not found."""

    @property
    def is_loaded(self) -> bool: ...

    def predict_batch(self, states: list[dict]) -> list[dict]:
        """
        Predict keep-fill value for each state dict.
        Each state dict must include resting-order fields (§3e of data-model.md).
        Returns list of {'keep_fill_prob_5s': float, 'keep_fill_qty_5s': float,
                         'keep_fill_prob_3s': float, 'keep_fill_qty_3s': float}.
        If not loaded: returns list of zero-filled dicts.
        """
```

---

## Contract 7: `ToxicityModel`

**File**: `models/toxicity_model.py`

```python
class ToxicityModel:

    def __init__(self, model_path: str) -> None:
        """Load model from .pkl file. Sets is_loaded = False if file not found."""

    @property
    def is_loaded(self) -> bool: ...

    def predict_batch(self, states: list[dict]) -> list[dict]:
        """
        Predict toxicity for each state dict.
        Returns list of {'signed_microprice_drift_5s_bp': float,
                         'adverse_selection_bp': float}.
        If not loaded: returns list of zero-filled dicts (safe fallback).
        """
```

---

## Contract 8: Dataset Builders (command-line tools)

All dataset builders follow the same CLI pattern as v1.1:

### `training/build_new_order_fill_v2.py`

```
python training/build_new_order_fill_v2.py \
  --dates 20251215,20251216,...  \
  --workers 4 \
  --output training/datasets/new_order_fill_v2_{date}.parquet
```

Output columns: see data-model.md §5a. One file per date.

### `training/build_resting_keep_dataset.py`

```
python training/build_resting_keep_dataset.py \
  --dates 20251215,20251216,...  \
  --workers 4 \
  --output training/datasets/resting_keep_{date}.parquet
```

Output columns: see data-model.md §5b. One file per date.

### `training/build_toxicity_dataset_v2.py`

```
python training/build_toxicity_dataset_v2.py \
  --dates 20251215,20251216,...  \
  --workers 4 \
  --output training/datasets/toxicity_v2_{date}.parquet
```

Output columns: see data-model.md §5c. One file per date.

---

## Contract 9: `validate_decision_log.py` (extended)

The existing `training/validate_decision_log.py` is extended to check v1.2 safety invariants:

```
python training/validate_decision_log.py \
  --date 20251219 \
  [--results-dir results/v1.2]
```

**New checks added for v1.2:**
- Verify no decision log entry has `available_to_send_qty < 0`
- Verify no decision log entry has `cum_filled_qty > target_qty`
- Verify no decision log entry has `cancel_pending_qty < 0` or `live_working_qty < 0`
- Verify no parent order has `completion_rate > 1.000` at end of log
- Report action distribution statistics (frequency of each action type)
- Report rate of `KEEP_EXISTING`/`CANCEL_*` actions when `active_order_exists = 1`

Output: PASS/FAIL per invariant, printed to stdout and written to `results/{version}/safety_report_{date}.json`.
