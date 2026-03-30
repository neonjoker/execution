from __future__ import annotations


def evaluate_cross_trigger(state: dict, toxicity_pred: dict, config: dict) -> dict:
    """
    Aggressive escalation trigger for repair and high-pressure states.
    """
    execution_mode = str(state.get("execution_mode", "ALPHA_CAPTURE"))
    schedule_gap_ratio = float(state.get("schedule_gap_ratio", 0.0))
    time_ratio = float(state.get("time_ratio", 0.0))
    required_rate = float(state.get("required_rate_to_complete", 0.0))
    stale_score = float(state.get("active_order_stale_score", 0.0))
    available_qty = int(state.get("available_to_send_qty", 0))
    toxicity = float(toxicity_pred.get("adverse_selection_bp", 0.0))
    keep_value = float(state.get("keep_value_hint", 0.0))

    trigger_threshold = float(config.get("cross_trigger_threshold", 0.65))
    toxicity_threshold = float(config.get("cross_toxicity_threshold_bp", 1.0))

    strength = 0.0
    if execution_mode == "COMPLETION_REPAIR":
        strength += 0.35
    strength += min(0.25, max(0.0, -schedule_gap_ratio) * 2.0)
    strength += min(0.15, required_rate * 0.15)
    strength += min(0.15, stale_score * 0.15)
    strength += 0.15 if time_ratio >= float(config.get("cross_tail_time_ratio", 0.85)) else 0.0
    strength += 0.1 if toxicity >= toxicity_threshold else 0.0
    strength += 0.05 if available_qty > 0 else -0.2
    strength += 0.05 if keep_value <= float(config.get("cross_keep_value_ceiling", 0.05)) else 0.0

    reasons = []
    if execution_mode == "COMPLETION_REPAIR":
        reasons.append("repair_mode")
    if schedule_gap_ratio < 0:
        reasons.append("schedule_lag")
    if time_ratio >= float(config.get("cross_tail_time_ratio", 0.85)):
        reasons.append("tail_window")
    if stale_score > 0.5:
        reasons.append("stale_order")
    if toxicity >= toxicity_threshold:
        reasons.append("toxic_flow")
    if available_qty <= 0:
        reasons.append("no_safe_inventory")

    return {
        "cross_trigger_flag": int(strength >= trigger_threshold and available_qty > 0),
        "cross_trigger_strength": float(strength),
        "cross_trigger_reason": "|".join(reasons) if reasons else "no_cross_pressure",
    }
