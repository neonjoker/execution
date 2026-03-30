from __future__ import annotations


def evaluate_reprice_trigger(state: dict, keep_pred: dict, config: dict) -> dict:
    """
    Stale-order repricing trigger. Advisory only; legality stays in safety checks.
    """
    active_order_exists = int(state.get("active_order_exists", 0))
    if not active_order_exists:
        return {
            "reprice_trigger_flag": 0,
            "reprice_trigger_strength": 0.0,
            "reprice_trigger_reason": "no_active_order",
        }

    age_sec = float(state.get("active_order_age_sec", 0.0))
    is_still_best = int(state.get("is_still_best", 0))
    levels_behind = int(state.get("levels_behind_best", 0))
    stale_score = float(state.get("active_order_stale_score", 0.0))
    schedule_gap_ratio = float(state.get("schedule_gap_ratio", 0.0))
    required_rate = float(state.get("required_rate_to_complete", 0.0))
    keep_prob = float(keep_pred.get("keep_fill_prob_3s", keep_pred.get("keep_fill_prob_5s", 0.0)))
    keep_qty = float(keep_pred.get("keep_fill_qty_5s", 0.0))

    age_threshold = float(config.get("reprice_age_threshold_sec", 20.0))
    keep_prob_floor = float(config.get("reprice_keep_prob_floor", 0.2))
    reprice_threshold = float(config.get("reprice_trigger_threshold", 0.5))

    age_component = min(1.0, age_sec / max(age_threshold, 1.0))
    queue_loss_component = min(1.0, max(0, levels_behind) / 3.0)
    keep_failure_component = max(0.0, keep_prob_floor - keep_prob) + (0.0 if keep_qty > 0 else 0.1)
    lag_component = max(0.0, -schedule_gap_ratio)
    rate_component = min(1.0, required_rate)

    strength = (
        0.25 * age_component
        + 0.25 * queue_loss_component
        + 0.2 * stale_score
        + 0.2 * keep_failure_component
        + 0.1 * (lag_component + rate_component)
    )
    if not is_still_best:
        strength += 0.2

    reasons = []
    if not is_still_best:
        reasons.append("lost_best")
    if levels_behind > 0:
        reasons.append("levels_behind")
    if age_sec >= age_threshold:
        reasons.append("aged_order")
    if keep_prob <= keep_prob_floor:
        reasons.append("weak_keep_value")
    if schedule_gap_ratio < 0:
        reasons.append("schedule_lag")

    return {
        "reprice_trigger_flag": int(strength >= reprice_threshold),
        "reprice_trigger_strength": float(strength),
        "reprice_trigger_reason": "|".join(reasons) if reasons else "stable_resting_order",
    }
