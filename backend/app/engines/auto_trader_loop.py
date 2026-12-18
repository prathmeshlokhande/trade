"""Automatic background PAPER/DEMO scheduler (runs Mon-Fri 09:15-15:30 IST when enabled).

SAFETY & HONESTY INVARIANTS:
- NEVER executes real-money LIVE orders (`LIVE_TRADING_ENABLED=false` enforced).
- Fetches real free delayed public index candles (Yahoo Finance v8) for NIFTY/BANKNIFTY/SENSEX/VIX.
- Option premiums are Black-Scholes proxies strictly tagged `SIMULATED_OPTION_PROXY` when no
  authorized broker option-chain feed is configured.
- Routes executions to official Upstox Sandbox if `UPSTOX_SANDBOX_ACCESS_TOKEN` is set,
  otherwise falls back transparently to local `PAPER_FALLBACK` DEMO ledger.
- Respects all risk limits (`₹250`/trade, `₹500`/day, max `2` trades/day, `1:2` net R:R, `1` open
  position, `15:15 IST` EOD square-off, kill switch).
"""

import asyncio
from datetime import datetime, timezone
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
DEFAULT_RESEARCH_CODES = ("ORB", "SR_BREAKOUT", "VOL_EXPANSION")

_state: dict[str, Any] = {
    "enabled": False,
    "running": False,
    "cycles_completed": 0,
    "last_run_utc": None,
    "last_run_ist": None,
    "last_decision": "IDLE",
    "last_error": "",
    "data_feed_label": "PUBLIC_YAHOO_INDEX + BS_SIMULATED_OPTION_PROXY",
    "live_trading_enabled": False,
}


def get_scheduler_status() -> dict[str, Any]:
    return {
        **_state,
        "market_open_ist": is_market_open_ist(),
        "timezone": "Asia/Kolkata",
        "poll_interval_seconds": get_settings().auto_paper_poll_seconds,
        "disclaimer": "PAPER/DEMO research scheduler only. Real-money LIVE execution is hard-locked OFF.",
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
        rows.append({"timestamp": int(ts), "open": float(o), "high": float(h), "low": float(l), "close": float(c), "volume": int(q["volume"][i] or 0)})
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


def run_single_auto_cycle(force_market_open: bool = False, candle_fetcher=None, vix_fetcher=None) -> dict[str, Any]:
    """Execute one idempotent, risk-checked automatic PAPER/DEMO cycle."""
    now_utc = datetime.now(timezone.utc)
    now_ist = now_utc.astimezone(KOLKATA_TZ)
    _state["last_run_utc"] = now_utc.isoformat()
    _state["last_run_ist"] = now_ist.isoformat()
    _state["cycles_completed"] += 1

    if not force_market_open and not is_market_open_ist(now_ist):
        _state["last_decision"] = "MARKET_CLOSED_IST"
        return {"decision": "MARKET_CLOSED_IST", "executed": False}

    fetch_fn = candle_fetcher or _fetch_public_5m_candles
    vix_val = (vix_fetcher or _fetch_public_vix)()

    db = SessionLocal()
    try:
        risk = get_risk_config(db)
        if risk["kill_switch_active"]:
            _state["last_decision"] = "KILL_SWITCH_ACTIVE"
            return {"decision": "KILL_SWITCH_ACTIVE", "executed": False}

        # 1. Monitor any open DEMO position first (SL / trailing / target / 15:15 IST EOD).
        open_pos = db.query(Position).filter(Position.mode == "DEMO", Position.status == "OPEN").first()
        if open_pos:
            inst = db.query(Instrument).filter(Instrument.id == open_pos.instrument_id).first()
            sym = inst.symbol if inst else "NIFTY"
            df = fetch_fn(TICKER_MAP.get(sym, "^NSEI"))
            if df.empty:
                _state["last_decision"] = "DATA_UNAVAILABLE_MONITOR"
                return {"decision": "DATA_UNAVAILABLE", "executed": False}
            spot = float(df["close"].iloc[-1])
            bs = black_scholes_greeks(spot, open_pos.strike, 5.0 / 365.0, vix_val / 100.0, option_type=open_pos.option_type)
            est_ltp = max(0.5, round(bs["price"], 2))
            tick_res = tick_demo_position(db, open_pos.id, est_ltp, strategy_code="PAPER_RESEARCH_AUTO", now_utc=now_utc)
            _state["last_decision"] = f"MONITOR:{tick_res['action']}"
            return {"decision": _state["last_decision"], "executed": tick_res["action"] == "CLOSED", "detail": tick_res}

        # 2. Evaluate explicitly enabled strategies, or fallback to top-3 research candidates for DEMO paper run.
        enabled_codes = {s.code for s in db.query(Strategy).filter(Strategy.is_enabled.is_(True)).all()}
        active_codes = enabled_codes if enabled_codes else set(DEFAULT_RESEARCH_CODES)
        strat_instances = [cls() for cls in ALL_STRATEGIES if cls.code in active_codes]

        for sym in ("SENSEX", "NIFTY", "BANKNIFTY"):  # SENSEX checked first (smallest ref lot = best fit for INR 15k)
            try:
                df = fetch_fn(TICKER_MAP[sym])
            except Exception as exc:
                _state["last_error"] = f"{sym}: {type(exc).__name__}: {exc}"
                continue
            if len(df) < 55:
                continue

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
                # Do NOT narrow SL artificially to force a trade; let risk engine reject cleanly if 1 lot > ₹250.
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
                    write_system_log(db, "INFO", "auto_trader", f"Auto PAPER/DEMO entry: {res['trading_symbol']} via {strat.code} [SIMULATED_OPTION_PROXY]")
                    db.commit()
                    _state["last_decision"] = f"ENTERED:{res['trading_symbol']}"
                    return {"decision": "ENTERED", "executed": True, "strategy": strat.code, "result": res}
                _state["last_decision"] = f"REJECTED:{sym}:{','.join(res.get('rejection_reasons', []))}"

        if _state["last_decision"].startswith("IDLE") or _state["last_decision"] == "MARKET_CLOSED_IST":
            _state["last_decision"] = "NO_SIGNAL_OR_RISK_FILTERED"
        return {"decision": _state["last_decision"], "executed": False}
    except Exception as exc:
        _state["last_error"] = f"{type(exc).__name__}: {exc}"
        logger.exception("Auto-trader cycle error")
        return {"decision": "ERROR", "executed": False, "error": _state["last_error"]}
    finally:
        db.close()


async def start_auto_trader_background_task() -> None:
    settings = get_settings()
    _state["enabled"] = bool(settings.auto_paper_scheduler_enabled)
    if not _state["enabled"]:
        _state["running"] = False
        return
    _state["running"] = True
    logger.info("Auto PAPER/DEMO scheduler started (poll=%ss, LIVE_TRADING_ENABLED=false)", settings.auto_paper_poll_seconds)
    try:
        while True:
            await asyncio.to_thread(run_single_auto_cycle)
            await asyncio.sleep(max(15, settings.auto_paper_poll_seconds))
    except asyncio.CancelledError:
        _state["running"] = False
        logger.info("Auto PAPER/DEMO scheduler stopped.")
        raise
