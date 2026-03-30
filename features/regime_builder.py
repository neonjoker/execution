from __future__ import annotations


class RegimeBuilder:
    """Small helper for v1.3 regime-like categorical fields."""

    @staticmethod
    def build(state: dict) -> dict:
        spread_bp = float(state.get("spread_bp", 0.0))
        vol_10s = float(state.get("vol_10s", 0.0))
        trade_volume_10s = float(state.get("trade_volume_10s", 0.0))
        minute_of_day = int(state.get("minute_of_day", 0))

        if spread_bp <= 3:
            spread_regime = "tight"
        elif spread_bp <= 8:
            spread_regime = "normal"
        else:
            spread_regime = "wide"

        if vol_10s <= 2:
            volatility_regime = "calm"
        elif vol_10s <= 8:
            volatility_regime = "normal"
        else:
            volatility_regime = "volatile"

        if trade_volume_10s <= 5_000:
            liquidity_bin = "thin"
        elif trade_volume_10s <= 50_000:
            liquidity_bin = "medium"
        else:
            liquidity_bin = "deep"

        if minute_of_day < 30:
            time_of_day_bin = "open"
        elif minute_of_day > 180:
            time_of_day_bin = "close"
        else:
            time_of_day_bin = "mid"

        return {
            "liquidity_bin": liquidity_bin,
            "spread_regime": spread_regime,
            "volatility_regime": volatility_regime,
            "participation_regime": "elevated" if trade_volume_10s > 50_000 else "normal",
            "time_of_day_bin": time_of_day_bin,
        }
