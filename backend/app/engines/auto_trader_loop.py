"""Automatic background PAPER/DEMO scheduler (runs Mon-Fri 09:15-15:30 IST).

STRICT REAL-DATA POLICY:
- Uses official read-only Upstox APIs (Analytics Token: V3 candles + V2 option chain + V3 WS).
- ZERO Black-Scholes proxy pricing in production trading signals or demo/paper entries.
- When real verified option data is unavailable, records `NO VERIFIED OPTION DATA – NO TRADE`.
- Hard safety lock: `LIVE_TRADING_ENABLED=false`. Real-money execution is impossible.
"""

import asyncio
from collections import deque
from datetime import datetime, timedelta, timezone
import logging
from typing import Any

import pandas as pd

from backend.app.core.config import get_settings
from backend.app.db.models import Instrument, Position, Strategy
from backend.app.db.session import SessionLocal
from backend.app.engines.demo_orchestrator import execute_demo_order, tick_demo_position
from backend.app.core.constants import DEFAULT_SQUAREOFF_IST
from backend.app.engines.market_calendar import KOLKATA_TZ, is_market_open_ist, validate_expiry_date
from backend.app.engines.paper_research import (
    DEFAULT_EXIT_METHOD,
    MODE_NAME as RESEARCH_MODE_NAME,
    submit_research_entry,
    tick_research_position,
    update_open_position_from_ws_tick,
)
from backend.app.engines.signal_pipeline import (
    describe_ema50_conditions,
    get_activity_snapshot,
    mark_eod_alert_sent,
    record_evaluation,
    record_pipeline_event,
    send_dedup_telegram,
)
from backend.app.engines.strategies import ALL_STRATEGIES
from backend.app.engines.upstox_market_data import (
    INDEX_INSTRUMENT_KEYS,
    UpstoxReadOnlyClient,
    _to_utc_dt,
    feed_manager,
    parse_upstox_option_chain_response,
)
from backend.app.services.audit_service import write_system_log
from backend.app.services.risk_service import get_risk_config

logger = logging.getLogger("auto_trader_loop")

DEFAULT_RESEARCH_CODES = ("EMA50_ENGULFING",)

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
    "last_data_status": "DATA UNAVAILABLE",
    "last_bar_age_seconds": None,
    "rejected_signals_count": 0,
    "data_feed_label": "UPSTOX_READ_ONLY (NO PROXY FALLBACK)",
    "live_trading_enabled": False,
}


def get_scheduler_status() -> dict[str, Any]:
    wl = feed_manager.get_watchlist()
    return {
        **_state,
        "paper_research_active": True,
        "paper_research_mode": RESEARCH_MODE_NAME,
        "data_status": wl["status"],
        "data_provider": wl["data_provider"],
        "ws_connected": wl["ws_connected"],
        "ws_state": wl["ws_state"],
        "token_configured": wl["token_configured"],
        "recent_rejections": list(_recent_rejections),
        "market_open_ist": is_market_open_ist(),
        "timezone": "Asia/Kolkata",
        "poll_interval_seconds": get_settings().auto_paper_poll_seconds,
        "disclaimer": (
            "NO VERIFIED OPTION DATA – NO TRADE unless authenticated Upstox feed is connected. "
            "Real-money LIVE execution is hard-locked OFF."
        ),
    }


def _fetch_upstox_5m_candles(symbol: str) -> pd.DataFrame:
    meta = INDEX_INSTRUMENT_KEYS.get(symbol.upper())
    if not meta:
        return pd.DataFrame()
    client = UpstoxReadOnlyClient()
    if not client.is_configured():
        return pd.DataFrame()
    bars = client.fetch_intraday_candles(meta["instrument_key"], unit="minutes", interval=5)
    if not bars:
        return pd.DataFrame()
    return pd.DataFrame(bars).drop_duplicates(subset=["time"]).sort_values("time").rename(columns={"time": "timestamp"}).tail(100).reset_index(drop=True)


def _fetch_upstox_option_chain(symbol: str) -> dict[str, Any]:
    meta = INDEX_INSTRUMENT_KEYS.get(symbol.upper())
    client = UpstoxReadOnlyClient()
    if not meta or not client.is_configured():
        return {"status": "DATA UNAVAILABLE", "rows": []}
    raw = client.fetch_option_chain(meta["instrument_key"], expiry_date=None)
    parsed = parse_upstox_option_chain_response(symbol.upper(), raw)
    if parsed.get("rows"):
        feed_manager.option_chain_cache[symbol.upper()] = parsed
    return parsed


def _fetch_upstox_vix() -> float | None:
    rec = feed_manager.ticks.get("INDIAVIX")
    if rec and rec.get("ltp") and rec["ltp"] > 0:
        return float(rec["ltp"])
    return None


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


def _find_verified_atm_leg(chain: dict[str, Any], option_type: str) -> dict[str, Any] | None:
    rows = chain.get("rows") or []
    if not rows:
        return None
    atm_row = next((r for r in rows if r.get("is_atm")), None)
    if not atm_row:
        return None
    leg = atm_row.get("ce" if option_type == "CE" else "pe") or {}
    ltp = leg.get("ltp")
    bid = leg.get("bid")
    ask = leg.get("ask")
    oi = leg.get("oi")
    if ltp is None or ltp <= 0 or bid is None or bid <= 0 or ask is None or ask < bid or oi is None:
        return None
    return {
        "instrument_key": leg.get("instrument_key"),
        "strike": float(atm_row["strike"]),
        "expiry_date": atm_row.get("expiry_date") or chain.get("expiry_date"),
        "ltp": float(ltp),
        "bid": float(bid),
        "ask": float(ask),
        "volume": int(leg.get("volume") or 0),
        "oi": int(oi),
    }


def _find_verified_contract_quote(chain: dict[str, Any], strike: float, option_type: str) -> dict[str, Any] | None:
    for r in chain.get("rows") or []:
        if abs(float(r.get("strike", -1)) - float(strike)) < 1e-6:
            leg = r.get("ce" if option_type == "CE" else "pe") or {}
            ltp = leg.get("ltp")
            if ltp is not None and float(ltp) > 0:
                return {"ltp": float(ltp), "bid": leg.get("bid"), "ask": leg.get("ask"), "oi": leg.get("oi")}
    return None


def run_single_auto_cycle(
    force_market_open: bool = False,
    candle_fetcher=None,
    option_chain_fetcher=None,
    vix_fetcher=None,
    now_utc_override: datetime | None = None,
) -> dict[str, Any]:
    """Execute one resilient, verified-data-only automatic PAPER/DEMO cycle."""
    poll_s = max(15, get_settings().auto_paper_poll_seconds)
    now_utc = now_utc_override or datetime.now(timezone.utc)
    now_ist = now_utc.astimezone(KOLKATA_TZ)
    _state["last_run_utc"] = now_utc.isoformat()
    _state["last_run_ist"] = now_ist.isoformat()
    _state["last_heartbeat_ist"] = now_ist.isoformat()
    _state["next_cycle_ist"] = (now_ist + timedelta(seconds=poll_s)).isoformat()
    _state["cycles_completed"] += 1

    if get_settings().migration_maintenance_mode:
        _state["last_decision"] = "MIGRATION_MAINTENANCE_MODE"
        _state["last_successful_cycle_ist"] = now_ist.isoformat()
        return {"decision": "MIGRATION_MAINTENANCE_MODE", "executed": False}

    if not force_market_open and not is_market_open_ist(now_ist):
        _state["last_decision"] = "MARKET_CLOSED_IST"
        _state["last_data_status"] = "MARKET_CLOSED"
        _state["last_successful_cycle_ist"] = now_ist.isoformat()
        _state["consecutive_errors"] = 0
        return {"decision": "MARKET_CLOSED_IST", "executed": False}

    db = SessionLocal()
    try:
        risk = get_risk_config(db)
        if risk["kill_switch_active"]:
            _state["last_decision"] = "KILL_SWITCH_ACTIVE"
            _state["last_successful_cycle_ist"] = now_ist.isoformat()
            return {"decision": "KILL_SWITCH_ACTIVE", "executed": False}

        # Enforce verified Upstox data unless caller explicitly injected BOTH candle & option chain fetchers (isolated unit tests).
        using_injected = candle_fetcher is not None and option_chain_fetcher is not None
        if not using_injected and not UpstoxReadOnlyClient().is_configured():
            _state["last_decision"] = "NO VERIFIED OPTION DATA – NO TRADE"
            _state["last_data_status"] = "DATA UNAVAILABLE"
            _state["last_successful_cycle_ist"] = now_ist.isoformat()
            _state["consecutive_errors"] = 0
            return {
                "decision": "NO VERIFIED OPTION DATA – NO TRADE",
                "executed": False,
                "reason": "UPSTOX_ANALYTICS_TOKEN not configured; simulated/Black-Scholes proxy pricing disabled.",
            }

        fetch_fn = candle_fetcher or _fetch_upstox_5m_candles
        chain_fn = option_chain_fetcher or _fetch_upstox_option_chain
        vix_val = (vix_fetcher or _fetch_upstox_vix)()

        # Explicit REST fallback refresh when Upstox V3 WS is disconnected (NEVER spoofed as WEBSOCKET_LIVE!).
        if not using_injected and not feed_manager.ws_connected and UpstoxReadOnlyClient().is_configured():
            try:
                cnt = feed_manager.refresh_indices_via_rest_fallback(now_utc=now_utc)
                if cnt > 0:
                    _state["last_data_status"] = "REST_FALLBACK"
                    send_dedup_telegram(
                        "REST_FALLBACK_ACTIVE",
                        f"[REST_FALLBACK ACTIVE] Upstox V3 WS disconnected ({feed_manager.last_error or 'unavailable'}).\nRefreshing NIFTY/BANKNIFTY/SENSEX/VIX via Upstox REST quotes ({cnt}/4).",
                        cooldown_seconds=1800.0,
                    )
            except Exception as exc_fb:
                logger.warning("REST fallback index refresh error: %s", exc_fb)

        # 1. Monitor any open DEMO position using ONLY ACTUAL option chain LTP (no Black-Scholes proxy!).
        demo_result: dict[str, Any] | None = None
        open_pos = db.query(Position).filter(Position.mode == "DEMO", Position.status == "OPEN").first()
        if open_pos:
            inst = db.query(Instrument).filter(Instrument.id == open_pos.instrument_id).first()
            sym = inst.symbol if inst else "NIFTY"
            chain = chain_fn(sym)
            q = _find_verified_contract_quote(chain, open_pos.strike, open_pos.option_type)
            if not q:
                _state["last_decision"] = "NO VERIFIED OPTION DATA – HOLD/NO ACTION"
                _state["last_data_status"] = "DATA UNAVAILABLE"
                demo_result = {"decision": "DATA_UNAVAILABLE", "executed": False}
            else:
                _state["last_data_status"] = chain.get("status", "VERIFIED LIVE")
                tick_res = tick_demo_position(db, open_pos.id, q["ltp"], strategy_code="UPSTOX_AUTO_PAPER", now_utc=now_utc)
                _state["last_decision"] = f"MONITOR:{tick_res['action']}"
                _state["last_successful_cycle_ist"] = now_ist.isoformat()
                _state["consecutive_errors"] = 0
                if tick_res["action"] in ("CLOSED", "TRAILING_UPDATED"):
                    write_system_log(db, "INFO", "auto_trader", f"Position {open_pos.trading_symbol}: {tick_res['action']}", metadata=tick_res)
                    db.commit()
                demo_result = {"decision": _state["last_decision"], "executed": tick_res["action"] == "CLOSED", "detail": tick_res}

        # 2. Evaluate sole active strategy (EMA50_ENGULFING) — block NEW entries at/after 15:15 IST!
        enabled_codes = {s.code for s in db.query(Strategy).filter(Strategy.is_enabled.is_(True)).all()}
        active_codes = enabled_codes if enabled_codes else set(DEFAULT_RESEARCH_CODES)
        strat_instances = [cls() for cls in ALL_STRATEGIES if cls.code in active_codes]
        allow_new_entries = now_ist.time() < DEFAULT_SQUAREOFF_IST

        any_feed_ok = False
        rejected_this_cycle = False
        if demo_result is None and allow_new_entries:
            for sym in ("NIFTY", "BANKNIFTY", "SENSEX"):
                try:
                    df = fetch_fn(sym)
                    chain = chain_fn(sym)
                except Exception as exc:
                    _state["last_error"] = f"{sym}: {type(exc).__name__}: {exc}"
                    _state["last_data_status"] = "DISCONNECTED"
                    write_system_log(db, "ERROR", "auto_trader", f"Upstox feed error for {sym}: {type(exc).__name__}: {exc}")
                    db.commit()
                    continue
                if len(df) < 55 or not chain.get("rows"):
                    continue

                any_feed_ok = True
                latest_ts = int(df["timestamp"].iloc[-1])
                _state["last_bar_age_seconds"] = max(0, int(now_utc.timestamp()) - latest_ts)
                _state["last_data_status"] = chain.get("status", "DELAYED")
                pcr_oi = chain.get("pcr_oi")

                for strat in strat_instances:
                    sig = strat.evaluate(df, {"vix": vix_val or 0.0, "pcr_oi": pcr_oi or 0.0})
                    if sig.action not in ("BUY CALL", "BUY PUT"):
                        continue
                    opt_type = "CE" if sig.action == "BUY CALL" else "PE"
                    leg = _find_verified_atm_leg(chain, opt_type)
                    if not leg:
                        _record_rejection(
                            db,
                            now_ist=now_ist,
                            symbol=sym,
                            strategy_code=strat.code,
                            option_type=opt_type,
                            strike=float(chain.get("atm_strike") or 0),
                            bar_ts=latest_ts,
                            planned_loss_inr=None,
                            max_risk_inr=risk["max_risk_per_trade_inr"],
                            reasons=["NO_VERIFIED_OPTION_QUOTE"],
                            reason_text="NO VERIFIED OPTION DATA – NO TRADE (missing LTP/bid/ask/OI).",
                        )
                        rejected_this_cycle = True
                        continue

                    exp_chk = validate_expiry_date(str(leg["expiry_date"] or ""), as_of=now_ist.date())
                    if not exp_chk["valid"]:
                        _record_rejection(
                            db,
                            now_ist=now_ist,
                            symbol=sym,
                            strategy_code=strat.code,
                            option_type=opt_type,
                            strike=leg["strike"],
                            bar_ts=latest_ts,
                            planned_loss_inr=None,
                            max_risk_inr=risk["max_risk_per_trade_inr"],
                            reasons=[exp_chk["reason"]],
                            reason_text=f"Expired/invalid expiry: {leg['expiry_date']}",
                        )
                        rejected_this_cycle = True
                        continue

                    entry_p = leg["ltp"]
                    sl_p = round(entry_p * 0.92, 2)
                    tp_p = round(entry_p * 1.24, 2)
                    res = execute_demo_order(
                        db,
                        symbol=sym,
                        option_type=opt_type,
                        strike=leg["strike"],
                        expiry_date=str(leg["expiry_date"]),
                        entry_price=entry_p,
                        stop_loss_price=sl_p,
                        target_price=tp_p,
                        bid=leg["bid"],
                        ask=leg["ask"],
                        strategy_code=strat.code,
                        market_data_source=chain.get("data_provider", "UPSTOX_V2_REST"),
                        lot_size_override=(feed_manager.verified_instruments.get(sym.upper()) or {}).get("lot_size"),
                        now_utc=now_utc,
                    )
                    if res.get("accepted"):
                        write_system_log(db, "INFO", "auto_trader", f"ENTERED {res['trading_symbol']} via {strat.code} [VERIFIED_UPSTOX_QUOTE]", metadata=res)
                        db.commit()
                        _state["last_decision"] = f"ENTERED:{res['trading_symbol']}"
                        _state["last_successful_cycle_ist"] = now_ist.isoformat()
                        _state["consecutive_errors"] = 0
                        demo_result = {"decision": "ENTERED", "executed": True, "strategy": strat.code, "result": res}
                        break

                    rejected_this_cycle = True
                    sizing = res.get("sizing") or {}
                    reasons = res.get("rejection_reasons") or [res.get("status", "REJECTED")]
                    _record_rejection(
                        db,
                        now_ist=now_ist,
                        symbol=sym,
                        strategy_code=strat.code,
                        option_type=opt_type,
                        strike=leg["strike"],
                        bar_ts=latest_ts,
                        planned_loss_inr=sizing.get("planned_loss_inr"),
                        max_risk_inr=risk["max_risk_per_trade_inr"],
                        reasons=reasons,
                        reason_text=str(sizing.get("reason") or res.get("error") or ""),
                    )
                    _state["last_decision"] = f"REJECTED:{sym}:{','.join(reasons)}"
                if demo_result is not None:
                    break

        # 3. Isolated SIGNAL-BASED UNLIMITED PAPER_RESEARCH cycle (strictly uses verified option chain quotes — NO Black-Scholes proxy!).
        research_result: dict[str, Any] | None = None
        try:
            open_res_pos = db.query(Position).filter(Position.mode == RESEARCH_MODE_NAME, Position.status == "OPEN").first()
            if open_res_pos:
                inst_r = db.query(Instrument).filter(Instrument.id == open_res_pos.instrument_id).first()
                sym_r = inst_r.symbol if inst_r else "NIFTY"
                chain_r = chain_fn(sym_r)
                q_r = _find_verified_contract_quote(chain_r, open_res_pos.strike, open_res_pos.option_type)
                if q_r:
                    df_r = fetch_fn(sym_r)
                    closes = df_r["close"].tail(3).tolist() if not df_r.empty else []
                    trend_rev = len(closes) == 3 and (
                        (open_res_pos.option_type == "CE" and closes[-1] < closes[-2] < closes[-3])
                        or (open_res_pos.option_type == "PE" and closes[-1] > closes[-2] > closes[-3])
                    )
                    research_result = tick_research_position(
                        db,
                        open_res_pos.id,
                        q_r["ltp"],
                        trend_reversed=trend_rev,
                        exit_method=DEFAULT_EXIT_METHOD,
                        strategy_code="EMA50_ENGULFING",
                        data_source_label=chain_r.get("data_provider", "UPSTOX_V2_REST"),
                        now_utc=now_utc,
                    )
            elif allow_new_entries:
                for sym_r in ("NIFTY", "BANKNIFTY", "SENSEX"):
                    try:
                        df_r = fetch_fn(sym_r)
                        chain_r = chain_fn(sym_r)
                    except Exception:
                        continue
                    if len(df_r) < 55 or not chain_r.get("rows"):
                        continue
                    any_feed_ok = True
                    latest_ts_r = int(df_r["timestamp"].iloc[-1])
                    cond_r = describe_ema50_conditions(df_r)
                    for strat_r in strat_instances:
                        sig_r = strat_r.evaluate(df_r, {"vix": vix_val or 0.0, "pcr_oi": chain_r.get("pcr_oi") or 0.0})
                        chain_prov = str(chain_r.get("data_provider") or "REST_FALLBACK")
                        chain_exch_dt = _to_utc_dt(chain_r.get("exchange_timestamp"))
                        if sig_r.action not in ("BUY CALL", "BUY PUT"):
                            record_evaluation(
                                symbol=sym_r,
                                strategy_code=strat_r.code,
                                conditions=cond_r,
                                direction="NONE",
                                signal_generated=False,
                                validation_result="NO_SIGNAL",
                                rejection_reason=sig_r.rationale[:120],
                                bar_ts=latest_ts_r,
                                data_provider=chain_prov,
                                exchange_timestamp=chain_exch_dt,
                                now_utc=now_utc,
                                db=db,
                            )
                            continue
                        opt_r = "CE" if sig_r.action == "BUY CALL" else "PE"
                        dedup_sig = f"PRES-SIG-{sym_r}-{strat_r.code}-{opt_r}-{latest_ts_r}"
                        record_pipeline_event(
                            "SIGNAL_DETECTED",
                            symbol=sym_r,
                            contract=f"{sym_r} {opt_r}",
                            mode=RESEARCH_MODE_NAME,
                            strategy_code=strat_r.code,
                            direction=opt_r,
                            reason=sig_r.rationale[:140],
                            dedup_key=dedup_sig,
                            signal_uid=dedup_sig,
                            data_provider=chain_prov,
                            exchange_timestamp=chain_exch_dt,
                            now_utc=now_utc,
                            db=db,
                        )
                        try:
                            send_dedup_telegram(
                                dedup_sig,
                                f"[SIGNAL DETECTED] {sym_r} {opt_r} ({strat_r.code})\n{sig_r.rationale[:160]}",
                                cooldown_seconds=300.0,
                            )
                        except Exception:
                            pass

                        leg_r = _find_verified_atm_leg(chain_r, opt_r)
                        if not leg_r:
                            record_evaluation(symbol=sym_r, strategy_code=strat_r.code, conditions=cond_r, direction=opt_r, signal_generated=True, validation_result="REJECTED", rejection_reason="NO_VERIFIED_OPTION_QUOTE", bar_ts=latest_ts_r, data_provider=chain_prov, exchange_timestamp=chain_exch_dt, signal_uid=dedup_sig, now_utc=now_utc, db=db)
                            record_pipeline_event("SIGNAL_REJECTED", symbol=sym_r, contract=f"{sym_r} {opt_r}", mode=RESEARCH_MODE_NAME, strategy_code=strat_r.code, direction=opt_r, reason="NO_VERIFIED_OPTION_QUOTE (missing LTP/bid/ask/OI)", dedup_key=f"REJ-{dedup_sig}", signal_uid=dedup_sig, data_provider=chain_prov, exchange_timestamp=chain_exch_dt, now_utc=now_utc, db=db)
                            continue
                        exp_r = validate_expiry_date(str(leg_r["expiry_date"] or ""), as_of=now_ist.date())
                        if not exp_r["valid"]:
                            record_evaluation(symbol=sym_r, strategy_code=strat_r.code, conditions=cond_r, direction=opt_r, signal_generated=True, validation_result="REJECTED", rejection_reason=exp_r["reason"], bar_ts=latest_ts_r, data_provider=chain_prov, exchange_timestamp=chain_exch_dt, signal_uid=dedup_sig, now_utc=now_utc, db=db)
                            record_pipeline_event("SIGNAL_REJECTED", symbol=sym_r, contract=f"{sym_r} {int(leg_r['strike'])} {opt_r}", mode=RESEARCH_MODE_NAME, strategy_code=strat_r.code, direction=opt_r, reason=exp_r["reason"], dedup_key=f"REJ-{dedup_sig}", signal_uid=dedup_sig, data_provider=chain_prov, exchange_timestamp=chain_exch_dt, now_utc=now_utc, db=db)
                            continue

                        record_pipeline_event(
                            "MARKET_DATA_VALIDATING",
                            symbol=sym_r,
                            contract=f"{sym_r} {leg_r['expiry_date']} {int(leg_r['strike'])} {opt_r}",
                            mode=RESEARCH_MODE_NAME,
                            strategy_code=strat_r.code,
                            direction=opt_r,
                            reason=f"Validating actual exchange timestamp ({chain_prov})",
                            signal_uid=dedup_sig,
                            data_provider=chain_prov,
                            exchange_timestamp=chain_exch_dt,
                            now_utc=now_utc,
                            db=db,
                        )
                        # NEVER reuse frozen yesterday WS timestamp!
                        eff_provider = chain_prov
                        eff_exch_dt = chain_exch_dt
                        ep_r = leg_r["ltp"]
                        bid_r, ask_r = leg_r["bid"], leg_r["ask"]
                        if (eff_exch_dt is None or (now_utc - eff_exch_dt).total_seconds() > 60.0) and not using_injected and leg_r.get("instrument_key"):
                            try:
                                fresh_q = UpstoxReadOnlyClient().fetch_verified_option_quote(str(leg_r["instrument_key"]))
                                if fresh_q and fresh_q.get("exchange_dt") is not None:
                                    eff_exch_dt = fresh_q["exchange_dt"]
                                    eff_provider = "REST_FALLBACK"
                                    if fresh_q.get("ltp") and fresh_q["ltp"] > 0:
                                        ep_r = float(fresh_q["ltp"])
                                    if fresh_q.get("bid") and fresh_q["bid"] > 0:
                                        bid_r = float(fresh_q["bid"])
                                    if fresh_q.get("ask") and fresh_q["ask"] >= (bid_r or 0):
                                        ask_r = float(fresh_q["ask"])
                            except Exception as exc_q:
                                logger.warning("REST quote timestamp lookup failed for %s: %s", leg_r.get("instrument_key"), exc_q)

                        sl_r = round(ep_r * 0.90, 2)
                        # Projected technical target (1:3 R:R gross) so post-charge net RR >= 1:2 is strictly verified!
                        tp_proj = round(ep_r + 3.0 * (ep_r - sl_r), 2)
                        rr = submit_research_entry(
                            db,
                            symbol=sym_r,
                            option_type=opt_r,
                            strike=leg_r["strike"],
                            expiry_date=str(leg_r["expiry_date"]),
                            entry_price=ep_r,
                            technical_stop_loss=sl_r,
                            planned_target_price=tp_proj,
                            bid=bid_r,
                            ask=ask_r,
                            volume=leg_r["volume"],
                            open_interest=leg_r["oi"],
                            strategy_code=strat_r.code,
                            exit_method=DEFAULT_EXIT_METHOD,
                            data_source_label=eff_provider,
                            exchange_timestamp=eff_exch_dt,
                            instrument_key=leg_r.get("instrument_key"),
                            signal_bar_ts=latest_ts_r,
                            now_utc=now_utc,
                        )
                        record_evaluation(
                            symbol=sym_r,
                            strategy_code=strat_r.code,
                            conditions=cond_r,
                            direction=opt_r,
                            signal_generated=True,
                            validation_result="ACCEPTED" if rr.get("accepted") else "REJECTED",
                            rejection_reason="" if rr.get("accepted") else ", ".join(rr.get("rejection_reasons") or []),
                            bar_ts=latest_ts_r,
                            data_provider=eff_provider,
                            exchange_timestamp=eff_exch_dt,
                            signal_uid=dedup_sig,
                            now_utc=now_utc,
                            db=db,
                        )
                        if rr.get("accepted"):
                            research_result = rr
                            break
                    if research_result is not None:
                        break
        except Exception as exc_r:
            logger.exception("Isolated PAPER_RESEARCH cycle error: %s", exc_r)

        if demo_result is not None:
            if research_result is not None:
                demo_result["paper_research"] = research_result
            return demo_result

        if not allow_new_entries:
            _state["last_successful_cycle_ist"] = now_ist.isoformat()
            _state["consecutive_errors"] = 0
            _state["last_decision"] = "EOD_ENTRY_CUTOFF_1515"
            # Send ONE concise Telegram EOD summary per trading day (even if 0 trades executed!).
            if now_ist.hour == 15 and now_ist.minute >= 16 and mark_eod_alert_sent(now_ist.date().isoformat()):
                try:
                    from backend.app.engines.paper_research import build_live_paper_snapshot
                    snap = build_live_paper_snapshot(db, RESEARCH_MODE_NAME)
                    act = get_activity_snapshot(db=db)
                    st = act["daily_signal_stats"]
                    sm = snap["summary"]
                    send_dedup_telegram(
                        f"EOD_SUMMARY:{now_ist.date().isoformat()}",
                        (
                            f"[EOD SUMMARY {now_ist.date().isoformat()}] PAPER_RESEARCH\n"
                            f"Signals: {st['detected']} detected | {st['accepted']} accepted | {st['rejected']} rejected\n"
                            f"Trades Today: {sm['today_closed_trades']} closed ({sm['today_winning_trades']}W/{sm['today_losing_trades']}L)\n"
                            f"Daily Net P&L: INR {sm['today_realized_pnl']:+.2f} | Charges: INR {sm['today_charges']:.2f}\n"
                            f"Balance: INR {sm['current_capital']:.2f}"
                        ),
                        cooldown_seconds=86000.0,
                    )
                except Exception:
                    pass
            return {"decision": "EOD_ENTRY_CUTOFF_1515", "executed": False, "paper_research": research_result}

        if any_feed_ok:
            _state["last_successful_cycle_ist"] = now_ist.isoformat()
            _state["consecutive_errors"] = 0
            if research_result and research_result.get("accepted") and not rejected_this_cycle:
                _state["last_decision"] = f"RESEARCH_ENTERED:{research_result['trading_symbol']}"
            elif not rejected_this_cycle:
                _state["last_decision"] = "NO_SIGNAL"
            return {
                "decision": _state["last_decision"],
                "executed": False,
                "research_executed": bool(research_result and research_result.get("accepted")),
                "paper_research": research_result,
            }

        _state["last_decision"] = "NO VERIFIED OPTION DATA – NO TRADE"
        return {"decision": "NO VERIFIED OPTION DATA – NO TRADE", "executed": False}
    except Exception as exc:
        _state["cycles_failed"] += 1
        _state["consecutive_errors"] += 1
        _state["last_error"] = f"{type(exc).__name__}: {exc}"
        _state["last_decision"] = "ERROR_WILL_RECOVER"
        logger.exception("Auto-trader cycle error")
        try:
            send_dedup_telegram(
                f"SCHEDULER_ERROR:{type(exc).__name__}",
                f"[SCHEDULER ERROR] {type(exc).__name__}: {exc}\nWatchdog will auto-recover.",
                cooldown_seconds=900.0,
            )
        except Exception:
            pass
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
    # Wire real-time Upstox V3 WS option ticks directly into live open-position MTM.
    feed_manager.on_option_tick = update_open_position_from_ws_tick

    db = SessionLocal()
    try:
        write_system_log(
            db,
            "INFO",
            "auto_trader",
            f"Auto PAPER/DEMO scheduler started (Upstox read-only required, WS option MTM enabled, fast 5s open-trade monitor, LIVE_TRADING_ENABLED=false)",
        )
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
            has_open = False
            try:
                db_chk = SessionLocal()
                try:
                    has_open = db_chk.query(Position).filter(Position.status == "OPEN").count() > 0
                finally:
                    db_chk.close()
            except Exception:
                pass
            backoff = min(30, 5 * _state["consecutive_errors"]) if _state["consecutive_errors"] > 0 else 0
            # Fast 5s monitoring while ANY trade is OPEN; normal poll interval when flat.
            base_sleep = 5 if has_open else max(15, settings.auto_paper_poll_seconds)
            await asyncio.sleep(base_sleep + backoff)
    except asyncio.CancelledError:
        _state["running"] = False
        logger.info("Auto PAPER/DEMO scheduler stopped.")
        raise
