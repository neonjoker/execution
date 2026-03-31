# Research: Adaptive TWAP v1.4 — Repair Loop Closure

**Branch**: `006-adaptive-twap-v14-repair` | **Date**: 2026-03-30

---

## R1: How to track recent fills without changing model feature contracts

**Decision**: Maintain a per-parent-order rolling fill buffer inside `twap_strategy.py` (not inside `StateBuilder`) and pass the computed `recent_fill_qty_10s` value into `StateBuilder.build()` via a new optional parameter.

**Rationale**: The fill tracking requires knowing which child orders belong to which parent order and when fills were received — information available in `twap_strategy.py`'s `on_order_fill` callback. The `StateBuilder` itself has no access to fill event history. By computing the value externally and passing it in, we avoid changing the `StateBuilder`'s data dependencies while replacing the hardcoded placeholder. The feature contract with models remains unchanged because `recent_fill_qty_10s` and `recent_fill_progress_ratio` already exist as state dict keys — they just receive real values instead of constants.

**Alternatives considered**:
- Embedding fill tracking inside `StateBuilder`: Rejected because `StateBuilder` is stateless by design and shared between online and offline paths. Adding per-order state would violate its contract.
- Using a separate `FillTracker` class: Viable but unnecessary complexity for a simple rolling buffer. A dict of deque per parent order in `twap_strategy.py` suffices.

---

## R2: What are safe initial repair prior weights

**Decision**: Start with `institution_prior_repair_weight = 0.05`, `institution_size_prior_repair_weight = 0.03`, `institution_top_action_repair_bonus = 0.01` as recommended in the v1.4 design doc.

**Rationale**: These are roughly 40% of the alpha-capture weights (0.12, 0.08, 0.03), providing conservative initial exposure. The v1.3 code audit showed that the institution prior has `top1_alignment = 15.58%` and `top3_alignment = 59.05%` in online use. Starting at 40% of alpha-capture weight limits downside risk while testing whether prior signal helps repair decisions. The weights are easily adjustable via config for subsequent A/B tests.

**Alternatives considered**:
- Using the same weights as alpha-capture (0.12, 0.08, 0.03): Rejected because repair mode has different dynamics and prior alignment in repair hasn't been validated yet.
- Using zero weights and only adjusting other parameters: Rejected because this was the v1.3 status quo and is explicitly the primary problem to fix.

---

## R3: What repair scoring weights enable trigger penetration without over-aggression

**Decision**: Adjust config values toward the constructor defaults as the starting experimental point:
- `repair_keep_penalty`: 0.05 → 0.15 (default 0.25, using 60%)
- `repair_cross_bonus`: 0.08 → 0.20 (default 0.3, using 67%)
- `repair_passive_bonus`: 0.05 → 0.12 (default 0.15, using 80%)
- `reprice_trigger_bonus`: 0.08 → 0.15 (default 0.2, using 75%)
- `cross_trigger_bonus`: 0.12 → 0.20 (default 0.3, using 67%)

**Rationale**: The v1.3 code audit quantified the problem: `CANCEL_AND_CROSS` has a base penalty of ~0.42 (churn 0.3 + cost ~0.12) but max bonus of only 0.23 with current weights. With the proposed weights: max bonus = 0.20 (repair_cross) + 1.25 * 0.20 (trigger) + 0.05 (prior) + 0.01 (top action) = 0.51, while KEEP_EXISTING receives -0.15 penalty. This makes cross competitive when triggers fire strongly in repair mode, without making it dominant in moderate-pressure situations. We use 60-80% of defaults rather than 100% to leave headroom for iteration.

**Alternatives considered**:
- Using full constructor defaults: Rejected as first step; too aggressive without backtest validation.
- Only adjusting `repair_keep_penalty` without increasing cross/reprice bonuses: Rejected because reducing KEEP_EXISTING score alone doesn't make cross/reprice positive enough — both sides need adjustment.
- Adding a separate `churn_penalty_repair` override: Rejected for scope control; adjusting bonuses achieves similar effect without a new parameter.

---

## R4: How to implement fill-progress ratio computation

**Decision**: `recent_fill_progress_ratio = recent_fill_qty_10s / max(expected_fill_need_10s, eps)` where `expected_fill_need_10s = required_rate_to_complete * 10.0`.

**Rationale**: This measures "how much did we actually fill in the last 10s vs how much did we need to fill per 10s to complete on schedule." When ratio >= 1.0, we're on track; when < 1.0, we're falling behind. This directly feeds into `progress_shortfall = max(0, 1 - ratio)` in the execution-mode classifier, making the pressure score respond to real fill velocity. The formula is simple, interpretable, and uses quantities already available in state.

**Alternatives considered**:
- Using a longer window (30s): Rejected because 10s provides faster feedback for repair decisions (timer fires every 3s).
- Using fill count instead of fill qty: Rejected because volume is what matters for completion, not order count.
- Tracking fill rate as a separate model input: Rejected for v1.4 (would require model retraining); kept as future option.

---

## R5: Lunch-break handling for fill-progress

**Decision**: Clear the fill buffer at session boundaries. Specifically, when `now` transitions from morning session (before 11:30) to afternoon session (after 13:00), drop all buffered fills from before 11:30.

**Rationale**: Pre-lunch fills should not inflate post-lunch progress ratios. The state builder already handles lunch-break boundaries for other rolling features (trade flow, order flow). The fill buffer follows the same convention: discard events that cross the session boundary.

**Alternatives considered**:
- Keeping a separate morning/afternoon buffer: Unnecessary complexity; simply clearing old entries is sufficient since the buffer only needs 10 seconds of history.

---

## R6: Pending-reprice lifecycle logging structure

**Decision**: Add three structured log events to the decision log JSONL:
1. `pending_reprice_created`: Written when `_execute_action` queues a `CANCEL_AND_*` action. Fields: `ts`, `parent_order_id`, `action_type`, `target_qty`, `target_price`.
2. `pending_reprice_executed`: Written when `_process_twap_slot` successfully submits the re-place order. Fields: `ts`, `parent_order_id`, `actual_qty`, `actual_price`.
3. `pending_reprice_dropped`: Written when the pending action is discarded. Fields: `ts`, `parent_order_id`, `drop_reason` (enum: `qty_below_lot`, `cancel_not_confirmed`, `available_qty_exhausted`, `superseded_by_new_action`).

**Rationale**: These three events form a complete lifecycle. Every created pending-reprice must end with exactly one executed or dropped event. The validation script can check this invariant. Using the existing decision-log JSONL file avoids creating a new log file.

**Alternatives considered**:
- Separate log file for pending-reprice events: Rejected; adds file management complexity and makes cross-referencing with decision logs harder.
- Inline fields in the main decision record: Rejected because pending-reprice lifecycle spans multiple timer ticks; a single decision record can't capture the full lifecycle.

---

## R7: Pressure score components output format

**Decision**: Add a `pressure_score_components` dict to the execution-mode return value with keys: `lag_pressure`, `rate_pressure`, `stale_pressure`, `progress_shortfall`, `tail_pressure`, and their individual weighted contributions.

**Rationale**: The execution-mode classifier already computes these components internally; surfacing them requires minimal code change (construct a dict before returning). This enables post-hoc analysis of why repair mode activated or didn't activate, and specifically shows whether the progress term is now contributing.

**Alternatives considered**:
- Logging only the total pressure score: Insufficient for diagnosing which component drove the decision.
- Adding components to the state dict: Would pollute the state namespace; better as a separate sub-dict in the mode_info return.
