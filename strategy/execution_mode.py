from __future__ import annotations


class ExecutionMode:
    ALPHA_CAPTURE = "ALPHA_CAPTURE"
    COMPLETION_REPAIR = "COMPLETION_REPAIR"


def classify_execution_mode(state: dict, config: dict) -> dict:
    """
    Rule-based execution mode classifier for v1.3.
    Returns stable fields for logging and scoring even when inputs are sparse.
    """
    schedule_gap_ratio = float(state.get("schedule_gap_ratio", 0.0))
    required_rate = float(state.get("required_rate_to_complete", state.get("remaining_rate", 0.0)))
    recent_fill_progress_ratio = float(state.get("recent_fill_progress_ratio", 0.0))
    time_ratio = float(state.get("time_ratio", 0.0))
    tail_window_flag = int(state.get("tail_window_flag", 0))
    stale_score = float(state.get("active_order_stale_score", 0.0))
    high_pressure_flag = int(state.get("high_pressure_flag", 0))

    lag_weight = float(config.get("repair_lag_weight", 1.0))
    rate_weight = float(config.get("repair_rate_weight", 0.35))
    stale_weight = float(config.get("repair_stale_weight", 0.3))
    tail_weight = float(config.get("repair_tail_weight", 0.25))
    progress_weight = float(config.get("repair_progress_weight", 0.5))

    repair_threshold = float(config.get("repair_mode_threshold", 0.35))
    hard_gap_threshold = float(config.get("repair_schedule_gap_threshold", -0.03))
    hard_tail_time_ratio = float(config.get("repair_tail_time_ratio", 0.85))
    activation_time_ratio = float(config.get("repair_activation_time_ratio", 0.82))
    force_time_ratio = float(config.get("repair_force_time_ratio", 0.92))

    lag_pressure = max(0.0, -schedule_gap_ratio)
    progress_shortfall = max(0.0, 1.0 - recent_fill_progress_ratio)
    tail_risk = max(0.0, time_ratio - hard_tail_time_ratio)
    tail_pressure = tail_weight * float(tail_window_flag or tail_risk > 0)
    pressure_score_components = {
        "lag_pressure": float(lag_weight * lag_pressure),
        "rate_pressure": float(rate_weight * required_rate),
        "stale_pressure": float(stale_weight * stale_score),
        "progress_shortfall": float(progress_weight * progress_shortfall),
        "tail_pressure": float(tail_pressure),
    }

    pressure_score = sum(pressure_score_components.values())

    reasons = []
    if high_pressure_flag:
        reasons.append("high_pressure_flag")
    if schedule_gap_ratio <= hard_gap_threshold:
        reasons.append("schedule_lag")
    if tail_window_flag:
        reasons.append("tail_window")
    if stale_score > 0.5:
        reasons.append("stale_order")
    if required_rate > float(config.get("repair_required_rate_threshold", 0.0)):
        reasons.append("required_rate")

    # Completion pressure should only dominate near the end of the parent order.
    # Earlier in the schedule we may record pressure signals, but we stay in
    # alpha-capture mode unless we are already in the late-stage execution window.
    late_stage_gate = bool(tail_window_flag or time_ratio >= activation_time_ratio)
    hard_force_gate = bool(tail_window_flag or time_ratio >= force_time_ratio)

    is_repair = (
        late_stage_gate and (
            pressure_score >= repair_threshold
            or (
                high_pressure_flag
                and (
                    stale_score > 0.65
                    or schedule_gap_ratio <= hard_gap_threshold
                )
            )
        )
    ) or (
        hard_force_gate
        and schedule_gap_ratio <= hard_gap_threshold
        and time_ratio >= hard_tail_time_ratio
    )

    return {
        "execution_mode": ExecutionMode.COMPLETION_REPAIR if is_repair else ExecutionMode.ALPHA_CAPTURE,
        "repair_mode_reason": "|".join(reasons) if reasons else "normal_alpha_capture",
        "pressure_score": float(pressure_score),
        "tail_risk_score": float(tail_risk),
        "late_stage_gate": int(late_stage_gate),
        "pressure_score_components": pressure_score_components,
    }
