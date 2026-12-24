"""Intelligent Dynamic Strategy Selection Engine (correlation- & regime-aware)."""

from typing import Any
import pandas as pd

from backend.app.engines.market_regime import classify_market_regime
from backend.app.engines.strategies import StrategySignal, build_all_strategies
from backend.app.engines.technical_analysis import atr, ema

# Strategy family buckets prevent correlated indicators from artificially inflating confidence.
FAMILY_MAP = {
    "EMA50_ENGULFING": "PRICE_ACTION",
    "TREND_FOLLOWING": "TREND",
    "EMA_CROSSOVER": "TREND",
    "SUPERTREND": "TREND",
    "MOMENTUM": "MOMENTUM",
    "MACD": "MOMENTUM",
    "ORB": "BREAKOUT",
    "SR_BREAKOUT": "BREAKOUT",
    "VOLUME_BREAKOUT": "BREAKOUT",
    "VWAP": "VALUE",
    "MEAN_REVERSION": "REVERSION",
    "BOLLINGER_BANDS": "REVERSION",
    "RSI_DIVERGENCE": "REVERSION",
    "OPTION_CHAIN_OI": "DERIVATIVES",
    "PCR_ANALYSIS": "DERIVATIVES",
    "ATR_VOLATILITY": "VOLATILITY",
    "VOL_EXPANSION": "VOLATILITY",
    "FALSE_BREAKOUT": "STRUCTURE",
    "MULTI_TIMEFRAME": "CONFIRMATION",
}


def select_best_decision(
    df: pd.DataFrame,
    context: dict[str, Any] | None = None,
    strategy_expectancy: dict[str, float] | None = None,
    min_distinct_families: int = 2,
    enabled_strategies: set[str] | None = None,
    validated_strategies: set[str] | None = None,
    require_enabled_and_validated: bool = False,
) -> dict[str, Any]:
    if len(df) < 25:
        return {
            "decision": "NO TRADE",
            "regime": "UNCERTAIN",
            "explanation": "Insufficient candles for regime detection and strategy evaluation.",
            "rejected_alternatives": [],
            "signals": [],
        }

    c = float(df["close"].iloc[-1])
    ef = float(ema(df["close"], 9).iloc[-1])
    es = float(ema(df["close"], 21).iloc[-1])
    cur_a = atr(df, 14).iloc[-1]
    atr_pct = ((float(cur_a) if pd.notna(cur_a) else c * 0.003) / c) * 100.0
    reg = classify_market_regime(c, ef, es, atr_pct, vix=(context or {}).get("vix"))
    regime_name = reg["regime"]

    exp_map = strategy_expectancy or {}
    all_signals: list[StrategySignal] = []
    call_families: dict[str, float] = {}
    put_families: dict[str, float] = {}
    rejected: list[dict[str, str]] = []

    for strat in build_all_strategies():
        if strat.code in ("MARKET_REGIME", "ENSEMBLE"):
            continue
        if enabled_strategies is not None and strat.code not in enabled_strategies:
            rejected.append({"strategy": strat.code, "reason": "STRATEGY_DISABLED"})
            continue
        if require_enabled_and_validated:
            if enabled_strategies is None or strat.code not in enabled_strategies:
                rejected.append({"strategy": strat.code, "reason": "STRATEGY_NOT_EXPLICITLY_ENABLED"})
                continue
            if validated_strategies is None or strat.code not in validated_strategies:
                rejected.append({"strategy": strat.code, "reason": "STRATEGY_NOT_VALIDATED"})
                continue

        sig = strat.evaluate(df, context)
        all_signals.append(sig)

        if sig.action not in ("BUY CALL", "BUY PUT"):
            rejected.append({"strategy": sig.strategy_code, "reason": sig.rejection_reason or sig.action})
            continue
        if regime_name not in sig.applicable_regimes:
            rejected.append({"strategy": sig.strategy_code, "reason": f"REGIME_MISMATCH ({regime_name})"})
            continue
        if sig.strategy_code in exp_map and exp_map[sig.strategy_code] < 0:
            rejected.append({"strategy": sig.strategy_code, "reason": f"NEGATIVE_VALIDATED_EXPECTANCY ({exp_map[sig.strategy_code]:.2f})"})
            continue

        fam = FAMILY_MAP.get(sig.strategy_code, sig.strategy_code)
        target = call_families if sig.action == "BUY CALL" else put_families
        # Keep max score per family so correlated indicators cannot double-count.
        target[fam] = max(target.get(fam, 0.0), sig.score)

    if call_families and put_families:
        decision = "NO TRADE"
        explanation = f"Conflicting independent families (CALL={sorted(call_families)}, PUT={sorted(put_families)})."
        score = 0.0
    elif len(call_families) >= min_distinct_families:
        decision = "BUY CALL"
        score = round(sum(call_families.values()) / len(call_families), 3)
        explanation = f"Regime {regime_name}: {len(call_families)} independent families aligned CALL ({sorted(call_families)})."
    elif len(put_families) >= min_distinct_families:
        decision = "BUY PUT"
        score = round(sum(put_families.values()) / len(put_families), 3)
        explanation = f"Regime {regime_name}: {len(put_families)} independent families aligned PUT ({sorted(put_families)})."
    else:
        decision = "NO TRADE"
        explanation = (
            f"Regime {regime_name}: insufficient independent family confirmation "
            f"(CALL families={len(call_families)}, PUT families={len(put_families)}, required={min_distinct_families})."
        )
        score = 0.0

    return {
        "decision": decision,
        "score_uncalibrated": score,
        "score_note": "Uncalibrated family-deduplicated score — NOT a probability of profit.",
        "regime": regime_name,
        "regime_rationale": reg["rationale"],
        "explanation": explanation,
        "call_families": sorted(call_families),
        "put_families": sorted(put_families),
        "rejected_alternatives": rejected,
    }
