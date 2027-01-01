"""Durable Live Signal Pipeline Telemetry & Deduplicated Telegram Alert Engine.

Persists every strategy evaluation and pipeline transition to the database
(`signal_evaluations` and `signal_pipeline_events`) so history survives
restarts and redeployments. The in-memory deque ring buffers are kept solely
as a lightweight hot cache, never as the permanent source of truth.
"""

from __future__ import annotations

from collections import deque
from datetime import datetime, timezone
import json
import logging
import time
from typing import Any
import uuid
import pandas as pd
from sqlalchemy import desc
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.core.constants import IST
from backend.app.db.models import Instrument, SignalEvaluation, SignalPipelineEvent
from backend.app.engines.technical_analysis import ema
from backend.app.engines.telegram_notifier import send_telegram_message

logger = logging.getLogger("signal_pipeline")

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

# In-memory hot cache ONLY (never the permanent source of truth).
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


def _to_utc_dt(val: datetime | str | None) -> datetime | None:
    if val is None:
        return None
    if isinstance(val, datetime):
        return val.astimezone(timezone.utc) if val.tzinfo else val.replace(tzinfo=timezone.utc)
    if isinstance(val, str) and val.strip():
        try:
            dt = datetime.fromisoformat(val.replace("Z", "+00:00"))
            return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            return None
    return None


def _lookup_instrument_id(db: Session, symbol: str) -> int | None:
    row = db.query(Instrument.id).filter(Instrument.symbol == symbol.upper()).first()
    return int(row[0]) if row else None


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
    data_provider: str | None = None,
    exchange_timestamp: datetime | str | None = None,
    data_age_seconds: float | None = None,
    signal_uid: str | None = None,
    eval_uid: str | None = None,
    trade_id: int | None = None,
    now_utc: datetime | None = None,
    db: Session | None = None,
) -> dict[str, Any]:
    utc_dt = _to_utc_dt(now_utc) or datetime.now(timezone.utc)
    now_ist = utc_dt.astimezone(IST)
    _roll_daily_if_needed(now_ist)

    sym_u = symbol.upper()
    dir_u = (direction or "NONE").upper()
    exch_dt = _to_utc_dt(exchange_timestamp)
    computed_age = (
        round((utc_dt - exch_dt).total_seconds(), 3)
        if data_age_seconds is None and exch_dt is not None
        else (round(float(data_age_seconds), 3) if data_age_seconds is not None else None)
    )

    # Deduplicate non-signal bar evaluations so the table stays clean & informative.
    eval_key = eval_uid or (
        f"EVAL:{sym_u}:{strategy_code}:{bar_ts}:{int(bool(signal_generated))}:{validation_result}"
        if bar_ts is not None
        else f"EVAL:{sym_u}:{strategy_code}:{utc_dt.isoformat()}:{uuid.uuid4().hex[:8]}"
    )
    if not signal_generated and bar_ts is not None and eval_key in _seen_eval_bar_keys:
        return {"eval_uid": eval_key, "deduplicated": True}
    if bar_ts is not None:
        _seen_eval_bar_keys.add(eval_key)

    entry = {
        "eval_uid": eval_key,
        "signal_uid": signal_uid,
        "timestamp_ist": now_ist.isoformat(),
        "created_at": utc_dt.isoformat(),
        "symbol": sym_u,
        "strategy_code": strategy_code,
        "ema50_trend": conditions.get("ema50_trend", "UNKNOWN"),
        "ema50": conditions.get("ema50"),
        "close": conditions.get("close"),
        "pullback": bool(conditions.get("pullback")),
        "engulfing": bool(conditions.get("engulfing")),
        "direction": dir_u,
        "signal_generated": bool(signal_generated),
        "validation_result": validation_result,
        "rejection_reason": rejection_reason,
        "data_provider": data_provider,
        "exchange_timestamp": exch_dt.isoformat() if exch_dt else None,
        "data_age_seconds": computed_age,
        "bar_ts": bar_ts,
        "trade_id": trade_id,
    }
    _evaluations.appendleft(entry)

    if db is not None:
        try:
            exists = db.query(SignalEvaluation.id).filter(SignalEvaluation.eval_uid == eval_key).first()
            if not exists:
                db.add(
                    SignalEvaluation(
                        eval_uid=eval_key,
                        signal_uid=signal_uid,
                        instrument_id=_lookup_instrument_id(db, sym_u),
                        symbol=sym_u,
                        strategy_code=strategy_code,
                        direction=dir_u,
                        ema50_trend=entry["ema50_trend"],
                        ema50=entry["ema50"],
                        close=entry["close"],
                        pullback=entry["pullback"],
                        engulfing=entry["engulfing"],
                        signal_generated=entry["signal_generated"],
                        validation_result=validation_result,
                        rejection_reason=rejection_reason,
                        data_provider=data_provider,
                        exchange_timestamp=exch_dt,
                        data_age_seconds=computed_age,
                        bar_ts=bar_ts,
                        trade_id=trade_id,
                        timestamp_ist=entry["timestamp_ist"],
                        created_at=utc_dt,
                    )
                )
                db.commit()
        except IntegrityError:
            db.rollback()
        except Exception as exc:
            db.rollback()
            logger.warning("Failed to persist SignalEvaluation %s: %s", eval_key, exc)

    return entry


def record_pipeline_event(
    stage: str,
    *,
    symbol: str,
    contract: str | None = None,
    mode: str = "PAPER_RESEARCH",
    strategy_code: str = "EMA50_ENGULFING",
    direction: str = "NONE",
    reason: str = "",
    dedup_key: str | None = None,
    signal_uid: str | None = None,
    data_provider: str | None = None,
    exchange_timestamp: datetime | str | None = None,
    data_age_seconds: float | None = None,
    trade_id: int | None = None,
    details: dict[str, Any] | None = None,
    now_utc: datetime | None = None,
    db: Session | None = None,
) -> dict[str, Any]:
    utc_dt = _to_utc_dt(now_utc) or datetime.now(timezone.utc)
    now_ist = utc_dt.astimezone(IST)
    _roll_daily_if_needed(now_ist)

    norm_stage = stage.upper()
    sym_u = symbol.upper()
    dir_u = (direction or "NONE").upper()
    contract_str = contract or sym_u
    exch_dt = _to_utc_dt(exchange_timestamp)
    computed_age = (
        round((utc_dt - exch_dt).total_seconds(), 3)
        if data_age_seconds is None and exch_dt is not None
        else (round(float(data_age_seconds), 3) if data_age_seconds is not None else None)
    )

    # Track deduplicated daily signal counters in hot cache.
    stat_key = dedup_key or f"{mode}:{sym_u}:{contract_str}:{norm_stage}:{now_ist.strftime('%Y-%m-%dT%H:%M')}"
    event_uid = dedup_key or f"EV:{mode}:{sym_u}:{norm_stage}:{utc_dt.isoformat()}:{uuid.uuid4().hex[:8]}"
    # Enforce column length safely for PostgreSQL.
    event_uid = event_uid[:180]
    sig_uid_safe = (signal_uid[:160] if signal_uid else None)

    if norm_stage == "SIGNAL_DETECTED" and stat_key not in _seen_signal_keys:
        _seen_signal_keys.add(stat_key)
        _daily_stats["detected"] += 1
    elif norm_stage == "SIGNAL_VALIDATED" and stat_key not in _seen_signal_keys:
        _seen_signal_keys.add(stat_key)
        _daily_stats["accepted"] += 1
    elif norm_stage == "SIGNAL_REJECTED" and stat_key not in _seen_signal_keys:
        _seen_signal_keys.add(stat_key)
        _daily_stats["rejected"] += 1

    ev = {
        "event_uid": event_uid,
        "signal_uid": sig_uid_safe,
        "timestamp_ist": now_ist.isoformat(),
        "created_at": utc_dt.isoformat(),
        "stage": norm_stage,
        "mode": mode,
        "symbol": sym_u,
        "contract": contract_str,
        "direction": dir_u,
        "strategy_code": strategy_code,
        "data_provider": data_provider,
        "exchange_timestamp": exch_dt.isoformat() if exch_dt else None,
        "data_age_seconds": computed_age,
        "reason": reason,
        "trade_id": trade_id,
        "details": details or {},
    }
    _pipeline_events.appendleft(ev)

    if db is not None:
        try:
            exists = db.query(SignalPipelineEvent.id).filter(SignalPipelineEvent.event_uid == event_uid).first()
            if not exists:
                db.add(
                    SignalPipelineEvent(
                        event_uid=event_uid,
                        signal_uid=sig_uid_safe,
                        stage=norm_stage,
                        mode=mode,
                        instrument_id=_lookup_instrument_id(db, sym_u),
                        symbol=sym_u,
                        contract=contract_str,
                        direction=dir_u,
                        strategy_code=strategy_code,
                        data_provider=data_provider,
                        exchange_timestamp=exch_dt,
                        data_age_seconds=computed_age,
                        reason=reason,
                        trade_id=trade_id,
                        details_json=json.dumps(details or {}),
                        timestamp_ist=ev["timestamp_ist"],
                        created_at=utc_dt,
                    )
                )
                db.commit()
        except IntegrityError:
            db.rollback()
        except Exception as exc:
            db.rollback()
            logger.warning("Failed to persist SignalPipelineEvent %s: %s", event_uid, exc)

    return ev


def mark_eod_alert_sent(date_ist_str: str) -> bool:
    """Return True if EOD alert has NOT been sent yet for this date and mark it sent."""
    if date_ist_str in _eod_alert_sent_dates:
        return False
    _eod_alert_sent_dates.add(date_ist_str)
    return True


def get_activity_snapshot(db: Session | None = None) -> dict[str, Any]:
    """Return durable DB-backed signal pipeline history (falling back to cache only if db is None)."""
    now_ist = datetime.now(timezone.utc).astimezone(IST)
    today_ist = now_ist.date().isoformat()
    _roll_daily_if_needed(now_ist)

    if db is not None:
        eval_rows = (
            db.query(SignalEvaluation)
            .order_by(desc(SignalEvaluation.created_at), desc(SignalEvaluation.id))
            .limit(60)
            .all()
        )
        ev_rows = (
            db.query(SignalPipelineEvent)
            .order_by(desc(SignalPipelineEvent.created_at), desc(SignalPipelineEvent.id))
            .limit(100)
            .all()
        )
        today_ev_rows = (
            db.query(SignalPipelineEvent.stage)
            .filter(SignalPipelineEvent.timestamp_ist.like(f"{today_ist}%"))
            .all()
        )
        detected = sum(1 for (st,) in today_ev_rows if st == "SIGNAL_DETECTED")
        accepted = sum(1 for (st,) in today_ev_rows if st == "SIGNAL_VALIDATED")
        rejected = sum(1 for (st,) in today_ev_rows if st == "SIGNAL_REJECTED")

        return {
            "date_ist": today_ist,
            "persistence_source": "DATABASE",
            "daily_signal_stats": {
                "detected": detected,
                "accepted": accepted,
                "rejected": rejected,
            },
            "evaluations": [
                {
                    "eval_uid": r.eval_uid,
                    "signal_uid": r.signal_uid,
                    "timestamp_ist": r.timestamp_ist,
                    "created_at": r.created_at.isoformat(),
                    "symbol": r.symbol,
                    "strategy_code": r.strategy_code,
                    "ema50_trend": r.ema50_trend,
                    "ema50": r.ema50,
                    "close": r.close,
                    "pullback": bool(r.pullback),
                    "engulfing": bool(r.engulfing),
                    "direction": r.direction,
                    "signal_generated": bool(r.signal_generated),
                    "validation_result": r.validation_result,
                    "rejection_reason": r.rejection_reason,
                    "data_provider": r.data_provider,
                    "exchange_timestamp": r.exchange_timestamp.isoformat() if r.exchange_timestamp else None,
                    "data_age_seconds": r.data_age_seconds,
                    "bar_ts": r.bar_ts,
                    "trade_id": r.trade_id,
                }
                for r in eval_rows
            ],
            "pipeline_events": [
                {
                    "event_uid": e.event_uid,
                    "signal_uid": e.signal_uid,
                    "timestamp_ist": e.timestamp_ist,
                    "created_at": e.created_at.isoformat(),
                    "stage": e.stage,
                    "mode": e.mode,
                    "symbol": e.symbol,
                    "contract": e.contract,
                    "direction": e.direction,
                    "strategy_code": e.strategy_code,
                    "data_provider": e.data_provider,
                    "exchange_timestamp": e.exchange_timestamp.isoformat() if e.exchange_timestamp else None,
                    "data_age_seconds": e.data_age_seconds,
                    "reason": e.reason,
                    "trade_id": e.trade_id,
                    "details": json.loads(e.details_json or "{}"),
                }
                for e in ev_rows
            ],
        }

    return {
        "date_ist": today_ist,
        "persistence_source": "MEMORY_CACHE",
        "daily_signal_stats": dict(_daily_stats),
        "evaluations": list(_evaluations)[:60],
        "pipeline_events": list(_pipeline_events)[:100],
    }
