"""Timeline-based progress calculator for A-share trading sessions."""

from __future__ import annotations
from datetime import datetime
from typing import Optional


# A-share trading session: 09:30–11:30 = 120 min, 13:00–14:57 = 117 min, total 237 min
_MORNING_START_H, _MORNING_START_M = 9, 30
_MORNING_END_H,   _MORNING_END_M   = 11, 30
_AFTERNOON_START_H, _AFTERNOON_START_M = 13, 0
_MARKET_CLOSE_H, _MARKET_CLOSE_M       = 14, 57

_MORNING_MINUTES   = 120  # 09:30–11:30
_AFTERNOON_MINUTES = 117  # 13:00–14:57
_TOTAL_MINUTES     = _MORNING_MINUTES + _AFTERNOON_MINUTES  # 237


def calc_progress_pct(strategy_time: Optional[datetime],
                      explicit_pct: Optional[float]) -> float:
    """
    Return progress percentage 0.0–100.0.

    Priority:
    1. explicit_pct if not None → use directly (clamped to 0–100)
    2. timeline-based from strategy_time
    3. 0.0 if strategy_time is None
    """
    if explicit_pct is not None:
        return max(0.0, min(100.0, float(explicit_pct)))

    if strategy_time is None:
        return 0.0

    h, m = strategy_time.hour, strategy_time.minute
    t_min = h * 60 + m  # minutes since midnight

    morning_start  = _MORNING_START_H  * 60 + _MORNING_START_M   # 570
    morning_end    = _MORNING_END_H    * 60 + _MORNING_END_M      # 690
    afternoon_start= _AFTERNOON_START_H* 60 + _AFTERNOON_START_M  # 780
    market_close   = _MARKET_CLOSE_H   * 60 + _MARKET_CLOSE_M     # 897

    if t_min < morning_start:
        return 0.0
    if t_min <= morning_end:
        elapsed = t_min - morning_start
        return elapsed / _TOTAL_MINUTES * 100.0
    if t_min < afternoon_start:
        # Midday break — pin at 120/237
        return _MORNING_MINUTES / _TOTAL_MINUTES * 100.0
    if t_min <= market_close:
        elapsed = _MORNING_MINUTES + (t_min - afternoon_start)
        return elapsed / _TOTAL_MINUTES * 100.0
    return 100.0
