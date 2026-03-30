# Module Contracts: Adaptive TWAP v1.3 (Repair)

**Branch**: `005-adaptive-twap-v13`
**Date**: 2026-03-28

These contracts define the public interfaces between the new v1.3 modules and the existing v1.2 architecture.

---

## Contract 1: `ExecutionMode`

**File**: `strategy/execution_mode.py`

```python
class ExecutionMode:
    ALPHA_CAPTURE = "ALPHA_CAPTURE"
    COMPLETION_REPAIR = "COMPLETION_REPAIR"


def classify_execution_mode(state: dict, config: dict) -> dict:
    """
    Returns:
        {
            "execution_mode": str,
            "repair_mode_reason": str,
            "pressure_score": float,
            "tail_risk_score": float,
        }
    """
```

Requirements:

- pure function or side-effect-free helper
- must not mutate ledger or state machine
- must return stable defaults for missing optional features

---

## Contract 2: `RepriceTrigger`

**File**: `strategy/reprice_trigger.py`

```python
def evaluate_reprice_trigger(state: dict, keep_pred: dict, config: dict) -> dict:
    """
    Returns:
        {
            "reprice_trigger_flag": int,
            "reprice_trigger_strength": float,
            "reprice_trigger_reason": str,
        }
    """
```

Requirements:

- only evaluates stale-order repricing attractiveness
- legal-action filtering remains outside the trigger
- if inactive, returns neutral values rather than `None`

---

## Contract 3: `CrossTrigger`

**File**: `strategy/cross_trigger.py`

```python
def evaluate_cross_trigger(state: dict, toxicity_pred: dict, config: dict) -> dict:
    """
    Returns:
        {
            "cross_trigger_flag": int,
            "cross_trigger_strength": float,
            "cross_trigger_reason": str,
        }
    """
```

Requirements:

- expresses urgency/toxicity-based aggressive escalation pressure
- must not override safety legality checks

---

## Contract 4: `InstitutionPolicyPrior`

**File**: `models/institution_policy_prior.py`

```python
class InstitutionPolicyPrior:

    def __init__(self, action_model_path: str, size_model_path: str | None = None) -> None: ...

    @property
    def is_loaded(self) -> bool: ...

    def predict_batch(self, states: list[dict]) -> list[dict]:
        """
        Returns:
            [
                {
                    "action_prior": dict[str, float],
                    "top_action": str,
                    "size_prior_ratio": float,
                }
            ]
        """
```

Requirements:

- neutral safe fallback if artifact missing
- bounded `size_prior_ratio`
- action keys must match the online unified action space exactly

---

## Contract 5: `ActionScorer` v1.3 Extension

**File**: `strategy/action_scorer.py`

```python
def score_and_select_batch(
    self,
    orders: list[tuple],
    now: datetime | None = None,
) -> list[tuple]:
    """
    Each tuple contains:
        (oid, po, state, candidate_actions, ledger_summary, mode_info, trigger_info, prior_info)

    Returns:
        (oid, chosen_action_or_none, score_details)
    """
```

`score_details` must expose:

- `base_score`
- `mode_bonus`
- `trigger_bonus`
- `institution_prior_bonus`
- `extra_penalty`
- `final_score`
- blocked reasons and candidate diagnostics

Requirements:

- blocked actions must remain inspectable in details
- safety filters still gate legality before submission
- missing optional models must degrade to neutral defaults

---

## Contract 6: Dataset Builder CLI

### `training/build_institution_action_dataset.py`

```text
python training/build_institution_action_dataset.py --dates 20251219 --workers 4
```

Output contract:

- one output file per date
- each row maps to the v1.3 action space
- ambiguous lifecycle samples must be excluded or flagged

### Existing v1.2 builders extended for v1.3

- `training/build_new_order_fill_v2.py`
- `training/build_resting_keep_dataset.py`
- `training/build_toxicity_dataset_v2.py`

Output contract:

- v1.3-required feature/label columns present
- labels use only post-decision information
- strategy-derived datasets continue to originate from `child_orders`

---

## Contract 7: Validation and Analysis Tools

### `training/validate_decision_log.py`

Must validate:

- v1.2 safety invariants
- decision-log parseability
- required v1.3 mode/trigger/prior fields
- blocked-action reason completeness for relevant rows

### Analysis scripts

- `training/analyze_incomplete_orders.py`
- `training/analyze_stale_orders.py`
- `training/analyze_trigger_activation.py`
- `training/analyze_institution_prior_alignment.py`

Each script must:

- accept date/results-dir style CLI inputs consistent with the repo
- produce non-empty structured output when relevant rows exist
- avoid requiring raw market data reprocessing if the needed information is already in logs/datasets
