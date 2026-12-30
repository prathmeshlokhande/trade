"""Live Signal Pipeline Telemetry & Deduplicated Telegram Alert Engine.

Provides complete intraday visibility without silently dropping any signal or error:
- Every strategy evaluation (`EMA50_ENGULFING` trend, pullback, engulfing, CE/PE, result & reason).
- Every trade pipeline transition:
    SIGNAL_DETECTED -> MARKET_DATA_VALIDATING -> SIGNAL_VALIDATED | SIGNAL_REJECTED
    -> PAPER_ENTRY_CREATED -> OPEN -> LIVE_MTM_UPDATED -> EXIT_TRIGGERED -> CLOSED
- Deduplicated daily counters (IST rollover): detected, accepted, rejected.
- Deduplicated Telegram alert helper (prevents alert spam on identical bar/error events).
"""

from __future__ import annotations

from collections import deque
from datetime import datetime, timezone
import time
from typing import Any
import pandas as pd

from backend.app.core.constants import IST
from backend.app.engines.technical_analysis import ema
from backend.app.engines.telegram_notifier import send_telegram_message

PIPELINE_STAGES = (
    "SIGNAL_DETECTED",
    "MARKET_DATA_VALIDATING",
    "SIGNAL_VALIDATED",
    "SIGNAL_REJECTED",
    "PAPER_ENTRY_CREATED",
    "OPEN",
    "LIVE_MTM_UPDATED",
    "EXIT_TRIGGERED",
    "CLOSED",
)

_evaluations: deque[dict[str, Any]] = deque(maxlen=120)
_pipeline_events: deque[dict[str, Any]] = deque(maxlen=200)
_daily_stats_date: str | None = None
_daily_stats: dict[str, int] = {"detected": 0, "accepted": 0, "rejected": 0}
_seen_signal_keys: set[str] = set()
_seen_eval_bar_keys: set[str] = set()
_alert_cooldowns: dict[str, float] = {}
_eod_alert_sent_dates: set[str] = set()


def _roll_daily_if_needed(now_ist: datetime) -> None:
    global _daily_stats_date
    d_str = now_ist.date().isoformat()
    if _daily_stats_date != d_str:
        _daily_stats_date = d_str
        _daily_stats["detected"] = 0
        _daily_stats["accepted"] = 0
        _daily_stats["rejected"] = 0
        _seen_signal_keys.clear()
        _seen_eval_bar_keys.clear()


def reset_for_tests() -> None:
    global _daily_stats_date
    _evaluations.clear()
    _pipeline_events.clear()
    _daily_stats_date = None
    _daily_stats["detected"] = 0
    _daily_stats["accepted"] = 0
    _daily_stats["rejected"] = 0
    _seen_signal_keys.clear()
    _seen_eval_bar_keys.clear()
    _alert_cooldowns.clear()
    _eod_alert_sent_dates.clear()


def send_dedup_telegram(event_key: str, text: str, cooldown_seconds: float = 300.0) -> dict[str, Any]:
    """Send Telegram alert at most once per `cooldown_seconds` for the same `event_key`."""
    now_m = time.monotonic()
    last = _alert_cooldowns.get(event_key)
    if last is not None and (now_m - last) < cooldown_seconds:
        return {"sent": False, "status": "DEDUP_COOLDOWN", "event_key": event_key}
    res = send_telegram_message(text)
    _alert_cooldowns[event_key] = now_m
    if len(_alert_cooldowns) > 1000:
        _alert_cooldowns.clear()
    return res


def describe_ema50_conditions(df: pd.DataFrame, ema_period: int = 50, pb_bars: int = 1) -> dict[str, Any]:
    """Read-only diagnostic summary of EMA50 Pullback + Engulfing conditions (does NOT alter strategy rules)."""
    if df is None or len(df) < ema_period + pb_bars + 2:
        return {"ema50_trend": "INSUFFICIENT_BARS", "pullback": False, "engulfing": False, "ema50": None, "close": None}
    ema_s = ema(df["close"], ema_period)
    ev = ema_s.iloc[-1]
    if pd.isna(ev):
        return {"ema50_trend": "WARMUP", "pullback": False, "engulfing": False, "ema50": None, "close": None}
    cur, prev = df.iloc[-1], df.iloc[-2]
    c_open, c_close = float(cur["open"]), float(cur["close"])
    p_open, p_close = float(prev["open"]), float(prev["close"])
    ema50 = float(ev)
    pb_down = all(float(df["close"].iloc[-1 - k]) < float(df["open"].iloc[-1 - k]) for k in range(1, pb_bars + 1))
    pb_up = all(float(df["close"].iloc[-1 - k]) > float(df["open"].iloc[-1 - k]) for k in range(1, pb_bars + 1))
    bull_eng = (c_close > c_open) and (p_close < p_open) and (c_close >= p_open) and (c_open <= p_close)
    bear_eng = (c_close < c_open) and (p_close > p_open) and (c_close <= p_open) and (c_open >= p_close)
    trend = "BULLISH (>EMA50)" if c_close > ema50 else ("BEARISH (<EMA50)" if c_close < ema50 else "AT_EMA50")
    return {
        "ema50_trend": trend,
        "ema50": round(ema50, 2),
        "close": round(c_close, 2),
        "pullback": bool(pb_down if c_close > ema50 else pb_up),
        "engulfing": bool(bull_eng if c_close > ema50 else bear_eng),
    }


def record_evaluation(
    *,
    symbol: str,
    strategy_code: str,
    conditions: dict[str, Any],
    direction: str | None,
    signal_generated: bool,
    validation_result: str,
    rejection_reason: str = "",
    bar_ts: int | None = None,
    now_utc: datetime | None = None,
) -> None:
    now_ist = (now_utc or datetime.now(timezone.utc)).astimezone(IST)
    _roll_daily_if_needed(now_ist)
    # Deduplicate non-signal bar evaluations so the table stays clean & informative.
    eval_key = f"{symbol}:{strategy_code}:{bar_ts}:{signal_generated}:{validation_result}"
    if not signal_generated and bar_ts is not None and eval_key in _seen_eval_bar_keys:
        return
    if bar_ts is not None:
        _seen_eval_bar_keys.add(eval_key)

    _evaluations.appendleft(
        {
            "timestamp_ist": now_ist.isoformat(),
            "symbol": symbol.upper(),
            "strategy_code": strategy_code,
            "ema50_trend": conditions.get("ema50_trend", "UNKNOWN"),
            "ema50": conditions.get("ema50"),
            "close": conditions.get("close"),
            "pullback": bool(conditions.get("pullback")),
            "engulfing": bool(conditions.get("engulfing")),
            "direction": direction or "NONE",
            "signal_generated": bool(signal_generated),
            "validation_result": validation_result,
            "rejection_reason": rejection_reason,
        }
    )


def record_pipeline_event(
    stage: str,
    *,
    symbol: str,
    contract: str | None = None,
    mode: str = "PAPER_RESEARCH",
    strategy_code: str = "EMA50_ENGULFING",
    reason: str = "",
    dedup_key: str | None = None,
    details: dict[str, Any] | None = None,
    now_utc: datetime | None = None,
) -> None:
    now_ist = (now_utc or datetime.now(timezone.utc)).astimezone(IST)
    _roll_daily_if_needed(now_ist)
    norm_stage = stage.upper()

    # Track deduplicated daily signal counters per unique signal key.
    stat_key = dedup_key or f"{mode}:{symbol}:{contract}:{norm_stage}:{now_ist.strftime('%Y-%m-%dT%H:%M')}"
    if norm_stage == "SIGNAL_DETECTED" and stat_key not in _seen_signal_keys:
        _seen_signal_keys.add(stat_key)
        _daily_stats["detected"] += 1
    elif norm_stage == "SIGNAL_VALIDATED" and stat_key not in _seen_signal_keys:
        _seen_signal_keys.add(stat_key)
        _daily_stats["accepted"] += 1
    elif norm_stage == "SIGNAL_REJECTED" and stat_key not in _seen_signal_keys:
        _seen_signal_keys.add(stat_key)
        _daily_stats["rejected"] += 1

    _pipeline_events.appendleft(
        {
            "timestamp_ist": now_ist.isoformat(),
            "stage": norm_stage,
            "mode": mode,
            "symbol": symbol.upper(),
            "contract": contract or symbol.upper(),
            "strategy_code": strategy_code,
            "reason": reason,
            "details": details or {},
        }
    )


def mark_eod_alert_sent(date_ist_str: str) -> bool:
    """Return True if EOD alert has NOT been sent yet for this date and mark it sent."""
    if date_ist_str in _eod_alert_sent_dates:
        return False
    _eod_alert_sent_dates.add(date_ist_str)
    return True


def get_activity_snapshot() -> dict[str, Any]:
    now_ist = datetime.now(timezone.utc).astimezone(IST)
    _roll_daily_if_needed(now_ist)
    return {
        "date_ist": now_ist.date().isoformat(),
        "daily_signal_stats": dict(_daily_stats),
        "evaluations": list(_evaluations)[:60],
        "pipeline_events": list(_pipeline_events)[:100],
    }
