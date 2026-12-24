"""M4: All 20 independent, configurable, causal quantitative strategy modules.

Each module exposes a uniform StrategySignal output contract:
- strategy_id, strategy_code, action ('BUY CALL' | 'BUY PUT' | 'HOLD' | 'EXIT' | 'NO TRADE')
- raw_score (uncalibrated [-1..1] magnitude — NEVER presented as win probability)
- stop_loss_ref, target_ref, trailing_rule, applicable_regimes, rationale, rejection_reason
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any
import numpy as np
import pandas as pd

from backend.app.engines.market_regime import classify_market_regime
from backend.app.engines.technical_analysis import atr, bollinger_bands, ema, macd, rsi, sma, supertrend, vwap


@dataclass
class StrategySignal:
    strategy_id: str
    strategy_code: str
    action: str  # BUY CALL / BUY PUT / HOLD / EXIT / NO TRADE
    score: float  # uncalibrated 0..1 strength
    entry_ref: float | None = None
    stop_loss_ref: float | None = None
    target_ref: float | None = None
    trailing_rule: str = "BE_AT_1R_THEN_ATR"
    applicable_regimes: list[str] = field(default_factory=list)
    rationale: str = ""
    rejection_reason: str = ""
    data_source: str = "SIMULATED"


class BaseStrategy(ABC):
    strategy_id: str
    code: str
    name: str
    applicable_regimes: list[str]
    min_bars: int = 30

    def __init__(self, params: dict[str, Any] | None = None) -> None:
        self.params = params or {}

    @abstractmethod
    def evaluate(self, df: pd.DataFrame, context: dict[str, Any] | None = None) -> StrategySignal: ...

    def _no_trade(self, reason: str, df: pd.DataFrame | None = None) -> StrategySignal:
        price = float(df["close"].iloc[-1]) if (df is not None and len(df) > 0) else None
        return StrategySignal(
            strategy_id=self.strategy_id,
            strategy_code=self.code,
            action="NO TRADE",
            score=0.0,
            entry_ref=price,
            applicable_regimes=self.applicable_regimes,
            rejection_reason=reason,
        )

    def _make(self, action: str, score: float, price: float, atr_val: float, rationale: str, sl_mult: float = 1.5, rr: float = 2.5) -> StrategySignal:
        risk = max(atr_val * sl_mult, price * 0.002)
        if action == "BUY CALL":
            sl, tp = round(price - risk, 2), round(price + risk * rr, 2)
        elif action == "BUY PUT":
            sl, tp = round(price + risk, 2), round(price - risk * rr, 2)
        else:
            sl, tp = None, None
        return StrategySignal(
            strategy_id=self.strategy_id,
            strategy_code=self.code,
            action=action,
            score=round(max(0.0, min(1.0, score)), 3),
            entry_ref=round(price, 2),
            stop_loss_ref=sl,
            target_ref=tp,
            applicable_regimes=self.applicable_regimes,
            rationale=rationale,
        )


def _cur_atr(df: pd.DataFrame, period: int = 14) -> float:
    a = atr(df, period).iloc[-1]
    return float(a) if pd.notna(a) else float(df["close"].iloc[-1]) * 0.003


class TrendFollowingStrategy(BaseStrategy):
    strategy_id, code, name, applicable_regimes, min_bars = "STR-01", "TREND_FOLLOWING", "Trend Following", ["BULLISH", "BEARISH"], 55

    def evaluate(self, df, context=None):
        if len(df) < self.min_bars:
            return self._no_trade("INSUFFICIENT_BARS", df)
        fast = sma(df["close"], self.params.get("fast_ma", 20))
        slow = sma(df["close"], self.params.get("slow_ma", 50))
        c, f, s = float(df["close"].iloc[-1]), float(fast.iloc[-1]), float(slow.iloc[-1])
        a = _cur_atr(df)
        if c > f > s and f > float(fast.iloc[-3]):
            return self._make("BUY CALL", 0.72, c, a, "Close > rising fast SMA > slow SMA.")
        if c < f < s and f < float(fast.iloc[-3]):
            return self._make("BUY PUT", 0.72, c, a, "Close < falling fast SMA < slow SMA.")
        return self._no_trade("NO_ALIGNED_TREND", df)


class MomentumStrategy(BaseStrategy):
    strategy_id, code, name, applicable_regimes, min_bars = "STR-02", "MOMENTUM", "Momentum Trading", ["BULLISH", "BEARISH", "HIGH_VOLATILITY"], 20

    def evaluate(self, df, context=None):
        p = self.params.get("roc_period", 10)
        if len(df) < max(self.min_bars, p + 2):
            return self._no_trade("INSUFFICIENT_BARS", df)
        roc = ((float(df["close"].iloc[-1]) / float(df["close"].iloc[-1 - p])) - 1.0) * 100.0
        thr = self.params.get("threshold", 0.4)
        c, a = float(df["close"].iloc[-1]), _cur_atr(df)
        if roc >= thr:
            return self._make("BUY CALL", min(0.9, 0.55 + roc / 4.0), c, a, f"ROC({p})={roc:.2f}% >= {thr}%.")
        if roc <= -thr:
            return self._make("BUY PUT", min(0.9, 0.55 + abs(roc) / 4.0), c, a, f"ROC({p})={roc:.2f}% <= -{thr}%.")
        return self._no_trade("MOMENTUM_BELOW_THRESHOLD", df)


class OpeningRangeBreakoutStrategy(BaseStrategy):
    strategy_id, code, name, applicable_regimes, min_bars = "STR-03", "ORB", "Opening Range Breakout", ["BULLISH", "BEARISH"], 10

    def evaluate(self, df, context=None):
        if len(df) < self.min_bars:
            return self._no_trade("INSUFFICIENT_BARS", df)
        n = min(self.params.get("range_bars", 3), len(df) - 2)
        orb_high, orb_low = float(df["high"].iloc[:n].max()), float(df["low"].iloc[:n].min())
        c, prev_c, a = float(df["close"].iloc[-1]), float(df["close"].iloc[-2]), _cur_atr(df)
        if prev_c <= orb_high < c:
            return self._make("BUY CALL", 0.75, c, a, f"Broke above opening range high {orb_high:.2f}.")
        if prev_c >= orb_low > c:
            return self._make("BUY PUT", 0.75, c, a, f"Broke below opening range low {orb_low:.2f}.")
        return self._no_trade("INSIDE_OPENING_RANGE", df)


class SupportResistanceBreakoutStrategy(BaseStrategy):
    strategy_id, code, name, applicable_regimes, min_bars = "STR-04", "SR_BREAKOUT", "Support & Resistance Breakout", ["BULLISH", "BEARISH", "SIDEWAYS"], 25

    def evaluate(self, df, context=None):
        lb = self.params.get("lookback", 20)
        if len(df) < lb + 2:
            return self._no_trade("INSUFFICIENT_BARS", df)
        res = float(df["high"].iloc[-lb - 1 : -1].max())
        sup = float(df["low"].iloc[-lb - 1 : -1].min())
        c, a = float(df["close"].iloc[-1]), _cur_atr(df)
        if c > res:
            return self._make("BUY CALL", 0.70, c, a, f"Closed above {lb}-bar resistance {res:.2f}.")
        if c < sup:
            return self._make("BUY PUT", 0.70, c, a, f"Closed below {lb}-bar support {sup:.2f}.")
        return self._no_trade("NO_SR_BREAK", df)


class VwapPullbackStrategy(BaseStrategy):
    strategy_id, code, name, applicable_regimes, min_bars = "STR-05", "VWAP", "VWAP Pullback", ["BULLISH", "BEARISH"], 15

    def evaluate(self, df, context=None):
        if len(df) < self.min_bars:
            return self._no_trade("INSUFFICIENT_BARS", df)
        v = vwap(df)
        c, prev_c, v_cur, prev_low, prev_high = (
            float(df["close"].iloc[-1]),
            float(df["close"].iloc[-2]),
            float(v.iloc[-1]),
            float(df["low"].iloc[-2]),
            float(df["high"].iloc[-2]),
        )
        a = _cur_atr(df)
        if prev_low <= v_cur and c > v_cur and c > prev_c:
            return self._make("BUY CALL", 0.68, c, a, f"Bullish reclaim off VWAP {v_cur:.2f}.")
        if prev_high >= v_cur and c < v_cur and c < prev_c:
            return self._make("BUY PUT", 0.68, c, a, f"Bearish rejection off VWAP {v_cur:.2f}.")
        return self._no_trade("NO_VWAP_PULLBACK", df)


class EmaCrossoverStrategy(BaseStrategy):
    strategy_id, code, name, applicable_regimes, min_bars = "STR-06", "EMA_CROSSOVER", "EMA Crossover", ["BULLISH", "BEARISH"], 30

    def evaluate(self, df, context=None):
        if len(df) < self.min_bars:
            return self._no_trade("INSUFFICIENT_BARS", df)
        ef = ema(df["close"], self.params.get("fast_ema", 9))
        es = ema(df["close"], self.params.get("slow_ema", 21))
        c, a = float(df["close"].iloc[-1]), _cur_atr(df)
        if ef.iloc[-2] <= es.iloc[-2] and ef.iloc[-1] > es.iloc[-1]:
            return self._make("BUY CALL", 0.70, c, a, "Bullish EMA 9/21 crossover.")
        if ef.iloc[-2] >= es.iloc[-2] and ef.iloc[-1] < es.iloc[-1]:
            return self._make("BUY PUT", 0.70, c, a, "Bearish EMA 9/21 crossover.")
        return self._no_trade("NO_FRESH_CROSSOVER", df)


class RsiDivergenceStrategy(BaseStrategy):
    strategy_id, code, name, applicable_regimes, min_bars = "STR-07", "RSI_DIVERGENCE", "RSI Divergence", ["SIDEWAYS", "BULLISH", "BEARISH"], 30

    def evaluate(self, df, context=None):
        if len(df) < self.min_bars:
            return self._no_trade("INSUFFICIENT_BARS", df)
        r = rsi(df["close"], self.params.get("rsi_period", 14))
        lb = self.params.get("swing_lookback", 10)
        p_now, p_prev = float(df["close"].iloc[-1]), float(df["close"].iloc[-lb])
        r_now, r_prev = float(r.iloc[-1]), float(r.iloc[-lb])
        a = _cur_atr(df)
        if p_now < p_prev and r_now > r_prev and r_now < 45:
            return self._make("BUY CALL", 0.66, p_now, a, "Bullish RSI divergence (lower price, higher RSI).")
        if p_now > p_prev and r_now < r_prev and r_now > 55:
            return self._make("BUY PUT", 0.66, p_now, a, "Bearish RSI divergence (higher price, lower RSI).")
        return self._no_trade("NO_RSI_DIVERGENCE", df)


class MacdMomentumStrategy(BaseStrategy):
    strategy_id, code, name, applicable_regimes, min_bars = "STR-08", "MACD", "MACD Momentum", ["BULLISH", "BEARISH"], 40

    def evaluate(self, df, context=None):
        if len(df) < self.min_bars:
            return self._no_trade("INSUFFICIENT_BARS", df)
        m = macd(df["close"], self.params.get("fast", 12), self.params.get("slow", 26), self.params.get("signal", 9))
        h_prev, h_now = m["histogram"].iloc[-2], m["histogram"].iloc[-1]
        if pd.isna(h_prev) or pd.isna(h_now):
            return self._no_trade("WARMUP_NAN", df)
        c, a = float(df["close"].iloc[-1]), _cur_atr(df)
        if h_prev <= 0 < h_now:
            return self._make("BUY CALL", 0.69, c, a, "MACD histogram flipped positive.")
        if h_prev >= 0 > h_now:
            return self._make("BUY PUT", 0.69, c, a, "MACD histogram flipped negative.")
        return self._no_trade("NO_MACD_FLIP", df)


class SupertrendStrategy(BaseStrategy):
    strategy_id, code, name, applicable_regimes, min_bars = "STR-09", "SUPERTREND", "Supertrend", ["BULLISH", "BEARISH"], 25

    def evaluate(self, df, context=None):
        if len(df) < self.min_bars:
            return self._no_trade("INSUFFICIENT_BARS", df)
        st = supertrend(df, self.params.get("period", 10), self.params.get("multiplier", 3.0))
        d_prev, d_now = int(st["direction"].iloc[-2]), int(st["direction"].iloc[-1])
        c, a = float(df["close"].iloc[-1]), _cur_atr(df)
        if d_prev == -1 and d_now == 1:
            return self._make("BUY CALL", 0.74, c, a, "Supertrend flipped bullish.")
        if d_prev == 1 and d_now == -1:
            return self._make("BUY PUT", 0.74, c, a, "Supertrend flipped bearish.")
        return self._no_trade("NO_SUPERTREND_FLIP", df)


class BollingerBandsStrategy(BaseStrategy):
    strategy_id, code, name, applicable_regimes, min_bars = "STR-10", "BOLLINGER_BANDS", "Bollinger Band Mean Reversion", ["SIDEWAYS", "LOW_VOLATILITY"], 25

    def evaluate(self, df, context=None):
        if len(df) < self.min_bars:
            return self._no_trade("INSUFFICIENT_BARS", df)
        bb = bollinger_bands(df["close"], self.params.get("period", 20), self.params.get("std_dev", 2.0))
        c, a = float(df["close"].iloc[-1]), _cur_atr(df)
        if c < float(bb["lower"].iloc[-1]):
            return self._make("BUY CALL", 0.63, c, a, "Price stretched below lower Bollinger Band.")
        if c > float(bb["upper"].iloc[-1]):
            return self._make("BUY PUT", 0.63, c, a, "Price stretched above upper Bollinger Band.")
        return self._no_trade("WITHIN_BANDS", df)


class AtrVolatilityBreakoutStrategy(BaseStrategy):
    strategy_id, code, name, applicable_regimes, min_bars = "STR-11", "ATR_VOLATILITY", "ATR Volatility Breakout", ["HIGH_VOLATILITY", "BULLISH", "BEARISH"], 20

    def evaluate(self, df, context=None):
        if len(df) < self.min_bars:
            return self._no_trade("INSUFFICIENT_BARS", df)
        a = _cur_atr(df, self.params.get("atr_period", 14))
        k = self.params.get("k", 1.2)
        prev_c, c = float(df["close"].iloc[-2]), float(df["close"].iloc[-1])
        move = c - prev_c
        if move >= a * k:
            return self._make("BUY CALL", 0.71, c, a, f"Bar expanded +{move:.2f} >= {k}*ATR.")
        if move <= -a * k:
            return self._make("BUY PUT", 0.71, c, a, f"Bar expanded {move:.2f} <= -{k}*ATR.")
        return self._no_trade("NO_ATR_EXPANSION", df)


class VolumeBreakoutStrategy(BaseStrategy):
    strategy_id, code, name, applicable_regimes, min_bars = "STR-12", "VOLUME_BREAKOUT", "Volume Breakout", ["BULLISH", "BEARISH"], 25

    def evaluate(self, df, context=None):
        if len(df) < self.min_bars:
            return self._no_trade("INSUFFICIENT_BARS", df)
        v_ma = float(df["volume"].iloc[-21:-1].mean())
        v_cur = float(df["volume"].iloc[-1])
        mult = self.params.get("spike_mult", 1.6)
        c, prev_c, a = float(df["close"].iloc[-1]), float(df["close"].iloc[-2]), _cur_atr(df)
        if v_ma > 0 and v_cur >= v_ma * mult:
            if c > prev_c:
                return self._make("BUY CALL", 0.69, c, a, f"Bullish volume spike ({v_cur/v_ma:.2f}x avg).")
            if c < prev_c:
                return self._make("BUY PUT", 0.69, c, a, f"Bearish volume spike ({v_cur/v_ma:.2f}x avg).")
        return self._no_trade("NO_VOLUME_SPIKE", df)


class OptionChainOiStrategy(BaseStrategy):
    strategy_id, code, name, applicable_regimes, min_bars = "STR-13", "OPTION_CHAIN_OI", "Option Chain OI Analysis", ["BULLISH", "BEARISH", "SIDEWAYS"], 5

    def evaluate(self, df, context=None):
        if len(df) < self.min_bars:
            return self._no_trade("INSUFFICIENT_BARS", df)
        ctx = context or {}
        ce_chg = float(ctx.get("ce_oi_change", 0.0))
        pe_chg = float(ctx.get("pe_oi_change", 0.0))
        if ce_chg == 0 and pe_chg == 0:
            return self._no_trade("NO_OI_CHANGE_CONTEXT", df)
        c, a = float(df["close"].iloc[-1]), _cur_atr(df)
        if pe_chg > ce_chg * 1.25 and pe_chg > 0:
            return self._make("BUY CALL", 0.67, c, a, "Put writing dominates Call writing in OI change.")
        if ce_chg > pe_chg * 1.25 and ce_chg > 0:
            return self._make("BUY PUT", 0.67, c, a, "Call writing dominates Put writing in OI change.")
        return self._no_trade("BALANCED_OI_BUILDUP", df)


class PcrConfirmationStrategy(BaseStrategy):
    strategy_id, code, name, applicable_regimes, min_bars = "STR-14", "PCR_ANALYSIS", "PCR-Based Confirmation", ["BULLISH", "BEARISH"], 5

    def evaluate(self, df, context=None):
        if len(df) < self.min_bars:
            return self._no_trade("INSUFFICIENT_BARS", df)
        pcr = (context or {}).get("pcr_oi")
        if pcr is None:
            return self._no_trade("NO_PCR_CONTEXT", df)
        c, a = float(df["close"].iloc[-1]), _cur_atr(df)
        if pcr >= self.params.get("bullish_pcr", 1.2):
            return self._make("BUY CALL", 0.64, c, a, f"Bullish PCR={pcr:.2f}.")
        if pcr <= self.params.get("bearish_pcr", 0.8):
            return self._make("BUY PUT", 0.64, c, a, f"Bearish PCR={pcr:.2f}.")
        return self._no_trade("NEUTRAL_PCR", df)


class MeanReversionStrategy(BaseStrategy):
    strategy_id, code, name, applicable_regimes, min_bars = "STR-15", "MEAN_REVERSION", "Mean Reversion", ["SIDEWAYS", "LOW_VOLATILITY"], 25

    def evaluate(self, df, context=None):
        if len(df) < self.min_bars:
            return self._no_trade("INSUFFICIENT_BARS", df)
        win = df["close"].iloc[-20:]
        mean, std = float(win.mean()), float(win.std(ddof=0))
        if std <= 0:
            return self._no_trade("ZERO_STD", df)
        c = float(df["close"].iloc[-1])
        z = (c - mean) / std
        thr = self.params.get("zscore_entry", 2.0)
        a = _cur_atr(df)
        if z <= -thr:
            return self._make("BUY CALL", 0.62, c, a, f"Oversold z-score={z:.2f}.")
        if z >= thr:
            return self._make("BUY PUT", 0.62, c, a, f"Overbought z-score={z:.2f}.")
        return self._no_trade("ZSCORE_NEUTRAL", df)


class MarketRegimeStrategy(BaseStrategy):
    strategy_id, code, name, applicable_regimes, min_bars = "STR-16", "MARKET_REGIME", "Market Regime Classification", ["BULLISH", "BEARISH", "SIDEWAYS", "HIGH_VOLATILITY", "LOW_VOLATILITY", "UNCERTAIN"], 25

    def evaluate(self, df, context=None):
        if len(df) < self.min_bars:
            return self._no_trade("INSUFFICIENT_BARS", df)
        c = float(df["close"].iloc[-1])
        ef = float(ema(df["close"], 9).iloc[-1])
        es = float(ema(df["close"], 21).iloc[-1])
        atr_pct = (_cur_atr(df) / c) * 100.0
        reg = classify_market_regime(c, ef, es, atr_pct, vix=(context or {}).get("vix"))
        return StrategySignal(
            strategy_id=self.strategy_id,
            strategy_code=self.code,
            action="HOLD",
            score=0.5,
            entry_ref=round(c, 2),
            applicable_regimes=[reg["regime"]],
            rationale=f"Regime={reg['regime']}: {reg['rationale']}",
        )


class MultiTimeframeStrategy(BaseStrategy):
    strategy_id, code, name, applicable_regimes, min_bars = "STR-17", "MULTI_TIMEFRAME", "Multi-Timeframe Confirmation", ["BULLISH", "BEARISH"], 25

    def evaluate(self, df, context=None):
        htf_bias = (context or {}).get("htf_bias")
        if htf_bias not in ("BULLISH", "BEARISH") or len(df) < self.min_bars:
            return self._no_trade("NO_HTF_CONTEXT", df)
        c = float(df["close"].iloc[-1])
        ef = float(ema(df["close"], 9).iloc[-1])
        es = float(ema(df["close"], 21).iloc[-1])
        a = _cur_atr(df)
        if htf_bias == "BULLISH" and c > ef > es:
            return self._make("BUY CALL", 0.76, c, a, "LTF trend aligned with BULLISH HTF bias.")
        if htf_bias == "BEARISH" and c < ef < es:
            return self._make("BUY PUT", 0.76, c, a, "LTF trend aligned with BEARISH HTF bias.")
        return self._no_trade("LTF_HTF_CONFLICT", df)


class FalseBreakoutDetectionStrategy(BaseStrategy):
    strategy_id, code, name, applicable_regimes, min_bars = "STR-18", "FALSE_BREAKOUT", "False Breakout Detection", ["SIDEWAYS", "HIGH_VOLATILITY", "UNCERTAIN"], 22

    def evaluate(self, df, context=None):
        if len(df) < self.min_bars:
            return self._no_trade("INSUFFICIENT_BARS", df)
        hi = float(df["high"].iloc[-21:-2].max())
        lo = float(df["low"].iloc[-21:-2].min())
        prev_h, prev_l, c, a = float(df["high"].iloc[-2]), float(df["low"].iloc[-2]), float(df["close"].iloc[-1]), _cur_atr(df)
        if prev_h > hi and c < hi:
            return self._make("BUY PUT", 0.67, c, a, f"Failed breakout above {hi:.2f} reclaimed inside range.")
        if prev_l < lo and c > lo:
            return self._make("BUY CALL", 0.67, c, a, f"Failed breakdown below {lo:.2f} reclaimed inside range.")
        return self._no_trade("NO_FALSE_BREAKOUT", df)


class VolatilityExpansionStrategy(BaseStrategy):
    strategy_id, code, name, applicable_regimes, min_bars = "STR-19", "VOL_EXPANSION", "Volatility Expansion & Contraction", ["LOW_VOLATILITY", "HIGH_VOLATILITY"], 30

    def evaluate(self, df, context=None):
        if len(df) < self.min_bars:
            return self._no_trade("INSUFFICIENT_BARS", df)
        bb = bollinger_bands(df["close"], 20, 2.0)
        widths = (bb["upper"] - bb["lower"]) / bb["middle"]
        prev_w, cur_w = float(widths.iloc[-2]), float(widths.iloc[-1])
        med_w = float(widths.dropna().median())
        c, prev_c, a = float(df["close"].iloc[-1]), float(df["close"].iloc[-2]), _cur_atr(df)
        if prev_w < med_w * 0.75 and cur_w > prev_w * 1.15:
            action = "BUY CALL" if c > prev_c else "BUY PUT"
            return self._make(action, 0.71, c, a, "Volatility squeeze expanding out of compression.")
        return self._no_trade("NO_SQUEEZE_EXPANSION", df)


class EnsembleStrategy(BaseStrategy):
    strategy_id, code, name, applicable_regimes, min_bars = "STR-20", "ENSEMBLE", "Ensemble Strategy", ["BULLISH", "BEARISH", "SIDEWAYS"], 55

    def evaluate(self, df, context=None):
        sub_classes = [TrendFollowingStrategy, VwapPullbackStrategy, SupertrendStrategy, MacdMomentumStrategy, VolumeBreakoutStrategy]
        votes = [cls().evaluate(df, context) for cls in sub_classes]
        calls = [v for v in votes if v.action == "BUY CALL"]
        puts = [v for v in votes if v.action == "BUY PUT"]
        if len(calls) >= 3 and len(puts) == 0:
            avg_s = float(np.mean([v.score for v in calls]))
            return self._make("BUY CALL", avg_s, float(df["close"].iloc[-1]), _cur_atr(df), f"Unanimous {len(calls)}/5 independent call votes.")
        if len(puts) >= 3 and len(calls) == 0:
            avg_s = float(np.mean([v.score for v in puts]))
            return self._make("BUY PUT", avg_s, float(df["close"].iloc[-1]), _cur_atr(df), f"Unanimous {len(puts)}/5 independent put votes.")
        return self._no_trade(f"NO_CONSENSUS (CE={len(calls)}, PE={len(puts)})", df)


class Ema50PullbackEngulfingStrategy(BaseStrategy):
    """50 EMA Pullback + Engulfing (Smart Risk — https://youtu.be/AmaS1hOvqbU).

    Rules:
    - Trend Filter: close > EMA(50) for BUY CALL (CE); close < EMA(50) for BUY PUT (PE).
    - Pullback: `pullback_bars` (default 1) consecutive counter-trend candle(s).
    - Trigger: Full-body engulfing candle in the direction of the 50 EMA trend.
    - Stop Loss: Swing low (CE) / swing high (PE) of the engulfing pattern.
    - Target: 1:1.5 to 1:3 R:R (default 1:2.0 R:R).
    """

    strategy_id = "STR-EMA50"
    code = "EMA50_ENGULFING"
    name = "50 EMA Pullback + Engulfing"
    applicable_regimes = ["BULLISH", "BEARISH"]
    min_bars = 55

    def evaluate(self, df: pd.DataFrame, context: dict[str, Any] | None = None) -> StrategySignal:
        ema_period = int(self.params.get("ema_period", 50))
        pb_bars = max(1, int(self.params.get("pullback_bars", 1)))
        rr = float(self.params.get("default_rr", 2.0))
        rr = max(1.5, min(3.0, rr))
        if len(df) < max(self.min_bars, ema_period + pb_bars + 2):
            return self._no_trade("INSUFFICIENT_BARS", df)

        ema_series = ema(df["close"], ema_period)
        ema_val = ema_series.iloc[-1]
        if pd.isna(ema_val):
            return self._no_trade("EMA50_WARMUP", df)

        cur = df.iloc[-1]
        prev = df.iloc[-2]
        c_open, c_close, c_low, c_high = float(cur["open"]), float(cur["close"]), float(cur["low"]), float(cur["high"])
        p_open, p_close, p_low, p_high = float(prev["open"]), float(prev["close"]), float(prev["low"]), float(prev["high"])
        ema50 = float(ema_val)

        pb_down = all(float(df["close"].iloc[-1 - k]) < float(df["open"].iloc[-1 - k]) for k in range(1, pb_bars + 1))
        pb_up = all(float(df["close"].iloc[-1 - k]) > float(df["open"].iloc[-1 - k]) for k in range(1, pb_bars + 1))

        bull_engulf = (c_close > c_open) and (p_close < p_open) and (c_close >= p_open) and (c_open <= p_close)
        bear_engulf = (c_close < c_open) and (p_close > p_open) and (c_close <= p_open) and (c_open >= p_close)

        if c_close > ema50 and pb_down and bull_engulf:
            sl = min(c_low, p_low)
            risk = c_close - sl
            if risk <= 0:
                return self._no_trade("INVALID_SWING_SL", df)
            tp = c_close + rr * risk
            return StrategySignal(
                strategy_id=self.strategy_id,
                strategy_code=self.code,
                action="BUY CALL",
                score=0.78,
                entry_ref=round(c_close, 2),
                stop_loss_ref=round(sl, 2),
                target_ref=round(tp, 2),
                trailing_rule="SWING_SL_AND_HYBRID_TRAILING",
                applicable_regimes=self.applicable_regimes,
                rationale=f"Close {c_close:.2f} > EMA50 {ema50:.2f} + {pb_bars}-bar pullback + bullish engulfing (SL swing {sl:.2f}, R:R 1:{rr:.1f}).",
            )

        if c_close < ema50 and pb_up and bear_engulf:
            sl = max(c_high, p_high)
            risk = sl - c_close
            if risk <= 0:
                return self._no_trade("INVALID_SWING_SL", df)
            tp = c_close - rr * risk
            return StrategySignal(
                strategy_id=self.strategy_id,
                strategy_code=self.code,
                action="BUY PUT",
                score=0.78,
                entry_ref=round(c_close, 2),
                stop_loss_ref=round(sl, 2),
                target_ref=round(tp, 2),
                trailing_rule="SWING_SL_AND_HYBRID_TRAILING",
                applicable_regimes=self.applicable_regimes,
                rationale=f"Close {c_close:.2f} < EMA50 {ema50:.2f} + {pb_bars}-bar pullback + bearish engulfing (SL swing {sl:.2f}, R:R 1:{rr:.1f}).",
            )

        return self._no_trade("NO_EMA50_PULLBACK_ENGULFING", df)


# Sole active strategy across the platform, API, and live PAPER_RESEARCH scheduler.
ALL_STRATEGIES: list[type[BaseStrategy]] = [
    Ema50PullbackEngulfingStrategy,
]


def build_all_strategies() -> list[BaseStrategy]:
    return [cls() for cls in ALL_STRATEGIES]
