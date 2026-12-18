"""Market Regime Detection Engine (6-state classifier)."""

from typing import Any


def classify_market_regime(
    close_price: float,
    ema_fast: float,
    ema_slow: float,
    atr_pct: float,
    vix: float | None = None,
    min_trend_spread_pct: float = 0.12,
    high_vol_atr_pct: float = 0.65,
    low_vol_atr_pct: float = 0.15,
    high_vix_threshold: float = 20.0,
) -> dict[str, Any]:
    """Classify market state deterministically from causal indicators."""
    if close_price <= 0 or ema_slow <= 0:
        return {
            "regime": "UNCERTAIN",
            "rationale": "Invalid or insufficient price/EMA inputs.",
            "eligible_strategies": ["NO_TRADE"],
        }

    spread_pct = ((ema_fast - ema_slow) / ema_slow) * 100.0
    if (vix is not None and vix >= high_vix_threshold) or atr_pct >= high_vol_atr_pct:
        return {
            "regime": "HIGH_VOLATILITY",
            "spread_pct": round(spread_pct, 3),
            "atr_pct": round(atr_pct, 3),
            "rationale": "Elevated ATR% or India VIX; favor strict reduced sizing or stand aside.",
            "eligible_strategies": ["ATR_VOLATILITY", "VOL_EXPANSION", "FALSE_BREAKOUT"],
        }

    if atr_pct <= low_vol_atr_pct:
        return {
            "regime": "LOW_VOLATILITY",
            "spread_pct": round(spread_pct, 3),
            "atr_pct": round(atr_pct, 3),
            "rationale": "Compressed volatility; avoid chasing breakouts until expansion confirms.",
            "eligible_strategies": ["BOLLINGER_BANDS", "VOL_EXPANSION", "MEAN_REVERSION"],
        }

    if spread_pct >= min_trend_spread_pct and close_price > ema_fast:
        return {
            "regime": "BULLISH",
            "spread_pct": round(spread_pct, 3),
            "atr_pct": round(atr_pct, 3),
            "rationale": "Fast EMA above slow EMA with price holding above fast EMA.",
            "eligible_strategies": ["TREND_FOLLOWING", "EMA_CROSSOVER", "VWAP", "ORB", "SUPERTREND"],
        }

    if spread_pct <= -min_trend_spread_pct and close_price < ema_fast:
        return {
            "regime": "BEARISH",
            "spread_pct": round(spread_pct, 3),
            "atr_pct": round(atr_pct, 3),
            "rationale": "Fast EMA below slow EMA with price trading beneath fast EMA.",
            "eligible_strategies": ["TREND_FOLLOWING", "EMA_CROSSOVER", "VWAP", "ORB", "SUPERTREND"],
        }

    if abs(spread_pct) < min_trend_spread_pct:
        return {
            "regime": "SIDEWAYS",
            "spread_pct": round(spread_pct, 3),
            "atr_pct": round(atr_pct, 3),
            "rationale": "Moving averages tightly coiled without directional separation.",
            "eligible_strategies": ["MEAN_REVERSION", "BOLLINGER_BANDS", "SR_BREAKOUT"],
        }

    return {
        "regime": "UNCERTAIN",
        "spread_pct": round(spread_pct, 3),
        "atr_pct": round(atr_pct, 3),
        "rationale": "Mixed price vs EMA signals; prefer capital preservation.",
        "eligible_strategies": ["MULTI_TIMEFRAME", "FALSE_BREAKOUT"],
    }
