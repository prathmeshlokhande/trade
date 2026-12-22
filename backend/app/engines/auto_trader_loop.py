"""Automatic background PAPER/DEMO scheduler (runs Mon-Fri 09:15-15:30 IST).

Includes:
- Automatic crash recovery & watchdog loop (never dies on transient error).
- Heartbeat timestamps: started_at_ist, last_heartbeat_ist, last_successful_cycle_ist, next_cycle_ist.
- Structured persistent execution logs written to `system_logs` (with per-bar dedup).
- Detailed `recent_rejections[]` ring buffer exposed to the dashboard via `/api/v1/demo/auto-status`.
- Real free delayed Yahoo Finance index feed (`^NSEI`, `^NSEBANK`, `^BSESN`, `^INDIAVIX`) with
  freshness measurement and strict no-fake-candle failure handling.
- HARD SAFETY: `LIVE_TRADING_ENABLED=false` enforced; risk limits are NEVER weakened silently.
"""

import asyncio
from collections import deque
from datetime import datetime, timedelta, timezone
import logging
from typing import Any
from urllib.parse import quote
import httpx
import pandas as pd

from backend.app.core.config import get_settings
from backend.app.db.models import Instrument, Position, Strategy
from backend.app.db.session import SessionLocal
from backend.app.engines.demo_orchestrator import execute_demo_order, tick_demo_position
from backend.app.engines.market_calendar import KOLKATA_TZ, is_market_open_ist, next_reference_expiry
from backend.app.engines.options_analytics import black_scholes_greeks
from backend.app.engines.paper_research import (
    DEFAULT_EXIT_METHOD,
    MODE_NAME as RESEARCH_MODE_NAME,
    submit_research_entry,
    tick_research_position,
)
from backend.app.engines.strategies import ALL_STRATEGIES
from backend.app.services.audit_service import write_system_log
from backend.app.services.risk_service import get_risk_config

logger = logging.getLogger("auto_trader_loop")

TICKER_MAP = {
    "NIFTY": "^NSEI",
    "BANKNIFTY": "^NSEBANK",
    "SENSEX": "^BSESN",
}
STRIKE_STEP_MAP = {"NIFTY": 50, "BANKNIFTY": 100, "SENSEX": 100}
DEFAULT_RESEARCH_CODES = ("ORB", "SR_BREAKOUT", "VOL_EXPANSION", "TREND_FOLLOWING", "MOMENTUM", "SUPERTREND", "MACD")

_recent_rejections: deque[dict[str, Any]] = deque(maxlen=40)
_seen_rejection_bar_keys: set[tuple[str, str, int]] = set()

_state: dict[str, Any] = {
    "enabled": False,
    "running": False,
    "started_at_ist": None,
    "cycles_completed": 0,
    "cycles_failed": 0,
    "consecutive_errors": 0,
    "restarts_recovered": 0,
    "last_heartbeat_ist": None,
    "last_run_utc": None,
    "last_run_ist": None,
    "last_successful_cycle_ist": None,
    "next_cycle_ist": None,
    "last_decision": "IDLE",
    "last_error": "",
    "last_data_status": "PENDING",
    "last_bar_age_seconds": None,
    "rejected_signals_count": 0,
    "data_feed_label": "PUBLIC_YAHOO_INDEX + BS_SIMULATED_OPTION_PROXY",
    "live_trading_enabled": False,
}


def get_scheduler_status() -> dict[str, Any]:
    return {
        **_state,
        "paper_research_active": True,
        "paper_research_mode": RESEARCH_MODE_NAME,
        "recent_rejections": list(_recent_rejections),
        "market_open_ist": is_market_open_ist(),
        "timezone": "Asia/Kolkata",
        "poll_interval_seconds": get_settings().auto_paper_poll_seconds,
        "disclaimer": "PAPER/DEMO + UNRESTRICTED PAPER_RESEARCH scheduler only. Real-money LIVE execution is hard-locked OFF.",
    }


def _fetch_public_5m_candles(ticker: str) -> pd.DataFrame:
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{quote(ticker)}?range=5d&interval=5m"
    resp = httpx.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=15.0)
    resp.raise_for_status()
    res = resp.json()["chart"]["result"][0]
    ts_list = res.get("timestamp") or []
    q = res["indicators"]["quote"][0]
    rows = []
    for i, ts in enumerate(ts_list):
        o, h, l, c = q["open"][i], q["high"][i], q["low"][i], q["close"][i]
        if None in (o, h, l, c) or o <= 0 or h < l or c <= 0:
            continue
        rows.append(
            {
                "timestamp": int(ts),
                "open": float(o),
                "high": float(h),
                "low": float(l),
                "close": float(c),
                "volume": int(q["volume"][i] or 0),
            }
        )
    if not rows:
        return pd.DataFrame()
    return pd.DataFrame(rows).drop_duplicates(subset=["timestamp"]).sort_values("timestamp").tail(100).reset_index(drop=True)


def _fetch_public_vix() -> float:
    try:
        df = _fetch_public_5m_candles("^INDIAVIX")
        if not df.empty:
            return max(8.0, min(60.0, float(df["close"].iloc[-1])))
    except Exception:
        pass
    return 13.5


def _record_rejection(
    db,
    *,
    now_ist: datetime,
    symbol: str,
    strategy_code: str,
    option_type: str,
    strike: float,
    bar_ts: int,
    planned_loss_inr: float | None,
    max_risk_inr: float,
    reasons: list[str],
    reason_text: str,
) -> None:
    _state["rejected_signals_count"] += 1
    entry = {
        "timestamp_ist": now_ist.isoformat(),
        "symbol": symbol,
        "strategy": strategy_code,
        "contract": f"{symbol} {int(strike)} {option_type}",
        "planned_loss_inr": planned_loss_inr,
        "max_risk_inr": max_risk_inr,
        "reasons": reasons,
        "detail": reason_text,
    }
    _recent_rejections.appendleft(entry)

    # Deduplicate DB system_logs per (symbol, strategy, 5m bar) to keep logs readable.
    key = (symbol, strategy_code, bar_ts)
    if key not in _seen_rejection_bar_keys:
        if len(_seen_rejection_bar_keys) > 2000:
            _seen_rejection_bar_keys.clear()
        _seen_rejection_bar_keys.add(key)
        write_system_log(
            db,
            "WARN",
            "auto_trader",
            f"REJECTED {symbol} {int(strike)} {option_type} ({strategy_code}): {', '.join(reasons)} | {reason_text}",
            metadata=entry,
        )
        db.commit()


def run_single_auto_cycle(force_market_open: bool = False, candle_fetcher=None, vix_fetcher=None, now_utc_override: datetime | None = None) -> dict[str, Any]:
    """Execute one resilient, risk-checked automatic PAPER/DEMO cycle."""
    poll_s = max(15, get_settings().auto_paper_poll_seconds)
    now_utc = now_utc_override or datetime.now(timezone.utc)
    now_ist = now_utc.astimezone(KOLKATA_TZ)
    _state["last_run_utc"] = now_utc.isoformat()
    _state["last_run_ist"] = now_ist.isoformat()
    _state["last_heartbeat_ist"] = now_ist.isoformat()
    _state["next_cycle_ist"] = (now_ist + timedelta(seconds=poll_s)).isoformat()
    _state["cycles_completed"] += 1

    if not force_market_open and not is_market_open_ist(now_ist):
        _state["last_decision"] = "MARKET_CLOSED_IST"
        _state["last_data_status"] = "MARKET_CLOSED"
        _state["last_successful_cycle_ist"] = now_ist.isoformat()
        _state["consecutive_errors"] = 0
        return {"decision": "MARKET_CLOSED_IST", "executed": False}

    fetch_fn = candle_fetcher or _fetch_public_5m_candles
    vix_val = (vix_fetcher or _fetch_public_vix)()

    db = SessionLocal()
    try:
        risk = get_risk_config(db)
        if risk["kill_switch_active"]:
            _state["last_decision"] = "KILL_SWITCH_ACTIVE"
            _state["last_successful_cycle_ist"] = now_ist.isoformat()
            return {"decision": "KILL_SWITCH_ACTIVE", "executed": False}

        # 1. Monitor any open DEMO position first (SL / trailing / target / 15:15 IST EOD).
        open_pos = db.query(Position).filter(Position.mode == "DEMO", Position.status == "OPEN").first()
        if open_pos:
            inst = db.query(Instrument).filter(Instrument.id == open_pos.instrument_id).first()
            sym = inst.symbol if inst else "NIFTY"
            df = fetch_fn(TICKER_MAP.get(sym, "^NSEI"))
            if df.empty:
                _state["last_decision"] = "DATA_UNAVAILABLE_MONITOR"
                _state["last_data_status"] = "EMPTY_FEED"
                return {"decision": "DATA_UNAVAILABLE", "executed": False}
            latest_ts = int(df["timestamp"].iloc[-1])
            _state["last_bar_age_seconds"] = max(0, int(now_utc.timestamp()) - latest_ts)
            _state["last_data_status"] = "OK_YAHOO_5M"

            spot = float(df["close"].iloc[-1])
            bs = black_scholes_greeks(spot, open_pos.strike, 5.0 / 365.0, vix_val / 100.0, option_type=open_pos.option_type)
            est_ltp = max(0.5, round(bs["price"], 2))
            tick_res = tick_demo_position(db, open_pos.id, est_ltp, strategy_code="PAPER_RESEARCH_AUTO", now_utc=now_utc)
            _state["last_decision"] = f"MONITOR:{tick_res['action']}"
            _state["last_successful_cycle_ist"] = now_ist.isoformat()
            _state["consecutive_errors"] = 0
            if tick_res["action"] in ("CLOSED", "TRAILING_UPDATED"):
                write_system_log(db, "INFO", "auto_trader", f"Position {open_pos.trading_symbol}: {tick_res['action']}", metadata=tick_res)
                db.commit()
            return {"decision": _state["last_decision"], "executed": tick_res["action"] == "CLOSED", "detail": tick_res}

        # 2. Evaluate explicitly enabled strategies, or top-3 research candidates for DEMO paper run.
        enabled_codes = {s.code for s in db.query(Strategy).filter(Strategy.is_enabled.is_(True)).all()}
        active_codes = enabled_codes if enabled_codes else set(DEFAULT_RESEARCH_CODES)
        strat_instances = [cls() for cls in ALL_STRATEGIES if cls.code in active_codes]

        any_feed_ok = False
        rejected_this_cycle = False
        for sym in ("SENSEX", "NIFTY", "BANKNIFTY"):
            try:
                df = fetch_fn(TICKER_MAP[sym])
            except Exception as exc:
                _state["last_error"] = f"{sym}: {type(exc).__name__}: {exc}"
                _state["last_data_status"] = "FEED_ERROR"
                write_system_log(db, "ERROR", "auto_trader", f"Market feed error for {sym}: {type(exc).__name__}: {exc}")
                db.commit()
                continue
            if len(df) < 55:
                continue

            any_feed_ok = True
            latest_ts = int(df["timestamp"].iloc[-1])
            _state["last_bar_age_seconds"] = max(0, int(now_utc.timestamp()) - latest_ts)
            _state["last_data_status"] = "OK_YAHOO_5M"

            spot = float(df["close"].iloc[-1])
            step = STRIKE_STEP_MAP[sym]
            atm_strike = float(round(spot / step) * step)
            expiry = next_reference_expiry(sym, now_ist.date())

            for strat in strat_instances:
                sig = strat.evaluate(df, {"vix": vix_val})
                if sig.action not in ("BUY CALL", "BUY PUT"):
                    continue
                opt_type = "CE" if sig.action == "BUY CALL" else "PE"
                bs = black_scholes_greeks(spot, atm_strike, 5.0 / 365.0, vix_val / 100.0, option_type=opt_type)
                entry_p = max(20.0, round(bs["price"], 2))
                sl_p = round(entry_p * 0.92, 2)
                tp_p = round(entry_p * 1.24, 2)
                res = execute_demo_order(
                    db,
                    symbol=sym,
                    option_type=opt_type,
                    strike=atm_strike,
                    expiry_date=expiry,
                    entry_price=entry_p,
                    stop_loss_price=sl_p,
                    target_price=tp_p,
                    bid=round(max(0.05, entry_p - 0.25), 2),
                    ask=round(entry_p + 0.25, 2),
                    strategy_code=strat.code,
                    market_data_source="SIMULATED_OPTION_PROXY",
                    now_utc=now_utc,
                )
                if res.get("accepted"):
                    write_system_log(db, "INFO", "auto_trader", f"ENTERED {res['trading_symbol']} via {strat.code} [SIMULATED_OPTION_PROXY]", metadata=res)
                    db.commit()
                    _state["last_decision"] = f"ENTERED:{res['trading_symbol']}"
                    _state["last_successful_cycle_ist"] = now_ist.isoformat()
                    _state["consecutive_errors"] = 0
                    return {"decision": "ENTERED", "executed": True, "strategy": strat.code, "result": res}

                rejected_this_cycle = True
                sizing = res.get("sizing") or {}
                reasons = res.get("rejection_reasons") or [res.get("status", "REJECTED")]
                _record_rejection(
                    db,
                    now_ist=now_ist,
                    symbol=sym,
                    strategy_code=strat.code,
                    option_type=opt_type,
                    strike=atm_strike,
                    bar_ts=latest_ts,
                    planned_loss_inr=sizing.get("planned_loss_inr"),
                    max_risk_inr=risk["max_risk_per_trade_inr"],
                    reasons=reasons,
                    reason_text=str(sizing.get("reason") or res.get("error") or ""),
                )
                _state["last_decision"] = f"REJECTED:{sym}:{','.join(reasons)}"

        # 3. Also run isolated UNRESTRICTED PAPER_RESEARCH cycle (₹25,000, no ₹250/₹500 cap, max 5 trades/day, dynamic exits).
        try:
            open_res_pos = db.query(Position).filter(Position.mode == RESEARCH_MODE_NAME, Position.status == "OPEN").first()
            if open_res_pos:
                inst_r = db.query(Instrument).filter(Instrument.id == open_res_pos.instrument_id).first()
                sym_r = inst_r.symbol if inst_r else "NIFTY"
                df_r = fetch_fn(TICKER_MAP.get(sym_r, "^NSEI"))
                if not df_r.empty:
                    spot_r = float(df_r["close"].iloc[-1])
                    bs_r = black_scholes_greeks(spot_r, open_res_pos.strike, 5.0 / 365.0, vix_val / 100.0, option_type=open_res_pos.option_type)
                    est_ltp_r = max(0.5, round(bs_r["price"], 2))
                    # Detect simple momentum reversal on underlying last 3 closes.
                    closes = df_r["close"].tail(3).tolist()
                    trend_rev = len(closes) == 3 and (
                        (open_res_pos.option_type == "CE" and closes[-1] < closes[-2] < closes[-3])
                        or (open_res_pos.option_type == "PE" and closes[-1] > closes[-2] > closes[-3])
                    )
                    tick_research_position(
                        db,
                        open_res_pos.id,
                        est_ltp_r,
                        trend_reversed=trend_rev,
                        exit_method=DEFAULT_EXIT_METHOD,
                        now_utc=now_utc,
                    )
            else:
                for sym_r in ("SENSEX", "NIFTY", "BANKNIFTY"):
                    try:
                        df_r = fetch_fn(TICKER_MAP[sym_r])
                    except Exception:
                        continue
                    if len(df_r) < 55:
                        continue
                    spot_r = float(df_r["close"].iloc[-1])
                    step_r = STRIKE_STEP_MAP[sym_r]
                    atm_r = float(round(spot_r / step_r) * step_r)
                    exp_r = next_reference_expiry(sym_r, now_ist.date())
                    entered_r = False
                    for strat_r in strat_instances:
                        sig_r = strat_r.evaluate(df_r, {"vix": vix_val})
                        if sig_r.action not in ("BUY CALL", "BUY PUT"):
                            continue
                        opt_r = "CE" if sig_r.action == "BUY CALL" else "PE"
                        bs_r = black_scholes_greeks(spot_r, atm_r, 5.0 / 365.0, vix_val / 100.0, option_type=opt_r)
                        ep_r = max(20.0, round(bs_r["price"], 2))
                        sl_r = round(ep_r * 0.90, 2)  # Initial technical stop (never narrowed!)
                        rr = submit_research_entry(
                            db,
                            symbol=sym_r,
                            option_type=opt_r,
                            strike=atm_r,
                            expiry_date=exp_r,
                            entry_price=ep_r,
                            technical_stop_loss=sl_r,
                            bid=round(max(0.05, ep_r - 0.25), 2),
                            ask=round(ep_r + 0.25, 2),
                            strategy_code=strat_r.code,
                            exit_method=DEFAULT_EXIT_METHOD,
                            data_source_label="SIMULATED_OPTION_PROXY",
                            now_utc=now_utc,
                        )
                        if rr.get("accepted"):
                            entered_r = True
                            _state["last_decision"] = f"RESEARCH_ENTERED:{rr['trading_symbol']}({strat_r.code})"
                            break
                    if entered_r:
                        break
        except Exception as exc_r:
            logger.exception("Isolated PAPER_RESEARCH cycle error: %s", exc_r)

        if any_feed_ok:
            _state["last_successful_cycle_ist"] = now_ist.isoformat()
            _state["consecutive_errors"] = 0
            if not rejected_this_cycle:
                _state["last_decision"] = "NO_SIGNAL"
            return {"decision": _state["last_decision"], "executed": False}

        _state["last_decision"] = "FEED_UNAVAILABLE"
        return {"decision": "FEED_UNAVAILABLE", "executed": False}
    except Exception as exc:
        _state["cycles_failed"] += 1
        _state["consecutive_errors"] += 1
        _state["last_error"] = f"{type(exc).__name__}: {exc}"
        _state["last_decision"] = "ERROR_WILL_RECOVER"
        logger.exception("Auto-trader cycle error")
        return {"decision": "ERROR", "executed": False, "error": _state["last_error"]}
    finally:
        db.close()


async def start_auto_trader_background_task() -> None:
    """Self-healing scheduler loop that automatically recovers from unexpected cycle errors."""
    settings = get_settings()
    _state["enabled"] = bool(settings.auto_paper_scheduler_enabled)
    if not _state["enabled"]:
        _state["running"] = False
        return

    now_ist = datetime.now(KOLKATA_TZ)
    _state["running"] = True
    _state["started_at_ist"] = now_ist.isoformat()
    _state["last_heartbeat_ist"] = now_ist.isoformat()

    db = SessionLocal()
    try:
        write_system_log(db, "INFO", "auto_trader", f"Auto PAPER/DEMO scheduler started (poll={settings.auto_paper_poll_seconds}s, LIVE_TRADING_ENABLED=false)")
        db.commit()
    finally:
        db.close()

    try:
        while True:
            try:
                await asyncio.to_thread(run_single_auto_cycle)
            except Exception as exc:
                _state["cycles_failed"] += 1
                _state["consecutive_errors"] += 1
                _state["restarts_recovered"] += 1
                _state["last_error"] = f"WATCHDOG_RECOVERED: {type(exc).__name__}: {exc}"
                logger.exception("Watchdog recovered auto-trader loop")
            backoff = min(30, 5 * _state["consecutive_errors"]) if _state["consecutive_errors"] > 0 else 0
            await asyncio.sleep(max(15, settings.auto_paper_poll_seconds) + backoff)
    except asyncio.CancelledError:
        _state["running"] = False
        logger.info("Auto PAPER/DEMO scheduler stopped.")
        raise
