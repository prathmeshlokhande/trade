"""Tests for automatic PAPER/DEMO scheduler: verified-data-only policy, rejections, lifecycle & recovery."""

from datetime import datetime, timezone
import pandas as pd
from sqlalchemy.orm import sessionmaker

from backend.app.db.models import Instrument, Position, SystemLog, Trade
from backend.app.db.seed import seed_database
import backend.app.engines.auto_trader_loop as loop_mod
from backend.app.engines.auto_trader_loop import get_scheduler_status, run_single_auto_cycle
from backend.app.services.risk_service import set_setting


def _breakout_df(base: float = 24000.0, jump: float = 150.0) -> pd.DataFrame:
    """Uptrend above 50 EMA + 1-bar pullback + bullish engulfing candle."""
    rows = []
    start_ts = int(datetime(2026, 12, 21, 3, 45, tzinfo=timezone.utc).timestamp())
    px = base
    for i in range(58):
        o = px
        c = px + 8.0
        rows.append({"timestamp": start_ts + i * 300, "open": o, "high": c + 2.0, "low": o - 2.0, "close": c, "volume": 10000})
        px = c
    # Pullback bar
    rows.append({"timestamp": start_ts + 58 * 300, "open": px, "high": px + 2.0, "low": px - 14.0, "close": px - 12.0, "volume": 9000})
    # Bullish engulfing trigger bar
    rows.append({"timestamp": start_ts + 59 * 300, "open": px - 13.0, "high": px + 6.0, "low": px - 15.0, "close": px + 5.0, "volume": 18000})
    return pd.DataFrame(rows)


def _verified_chain(strike: float = 24150.0, ltp: float = 120.0, expiry: str = "2026-12-29") -> dict:
    return {
        "status": "VERIFIED LIVE",
        "data_provider": "UPSTOX_V2_REST",
        "exchange_timestamp": "2026-12-21T05:00:00+00:00",
        "atm_strike": strike,
        "expiry_date": expiry,
        "pcr_oi": 1.05,
        "rows": [
            {
                "strike": strike,
                "expiry_date": expiry,
                "is_atm": True,
                "ce": {"ltp": ltp, "bid": ltp - 0.5, "ask": ltp + 0.5, "volume": 50000, "oi": 200000},
                "pe": {"ltp": ltp, "bid": ltp - 0.5, "ask": ltp + 0.5, "volume": 50000, "oi": 210000},
            }
        ],
    }


def test_auto_trader_status_never_enables_live(client):
    res = client.get("/api/v1/demo/auto-status")
    assert res.status_code == 200
    body = res.json()
    assert body["live_trading_enabled"] is False
    assert body["timezone"] == "Asia/Kolkata"
    assert "last_successful_cycle_ist" in body
    assert "next_cycle_ist" in body
    assert "recent_rejections" in body


def test_auto_trader_refuses_trade_without_verified_upstox_data(test_db_engine, monkeypatch):
    Session = sessionmaker(bind=test_db_engine, autoflush=False, autocommit=False, expire_on_commit=False)
    s = Session()
    seed_database(s)
    s.commit()
    s.close()
    monkeypatch.setattr(loop_mod, "SessionLocal", Session)

    res = run_single_auto_cycle(force_market_open=True)
    assert res["executed"] is False
    assert res["decision"] == "NO VERIFIED OPTION DATA – NO TRADE"


def test_auto_trader_kill_switch_rejection_logging_and_feed_failure(test_db_engine, monkeypatch):
    Session = sessionmaker(bind=test_db_engine, autoflush=False, autocommit=False, expire_on_commit=False)
    s = Session()
    seed_database(s)
    set_setting(s, "kill_switch_active", True, "RISK")
    s.commit()
    s.close()

    monkeypatch.setattr(loop_mod, "SessionLocal", Session)
    loop_mod._recent_rejections.clear()
    loop_mod._seen_rejection_bar_keys.clear()
    loop_mod._state["rejected_signals_count"] = 0

    res_ks = run_single_auto_cycle(
        force_market_open=True,
        candle_fetcher=lambda _t: pd.DataFrame(),
        option_chain_fetcher=lambda _t: {"status": "DATA UNAVAILABLE", "rows": []},
        vix_fetcher=lambda: 13.5,
    )
    assert res_ks["decision"] == "KILL_SWITCH_ACTIVE" and res_ks["executed"] is False

    s = Session()
    set_setting(s, "kill_switch_active", False, "RISK")
    s.commit()
    s.close()

    def boom(_t):
        raise RuntimeError("upstox offline")

    now_open = datetime(2026, 12, 21, 5, 0, tzinfo=timezone.utc)
    res_err = run_single_auto_cycle(
        force_market_open=True,
        candle_fetcher=boom,
        option_chain_fetcher=lambda _t: _verified_chain(),
        vix_fetcher=lambda: 13.5,
        now_utc_override=now_open,
    )
    assert res_err["executed"] is False
    assert "upstox offline" in get_scheduler_status()["last_error"]

    # Breakout signal with real option quote exceeding strict INR 250 budget -> rejected with telemetry
    res_rej = run_single_auto_cycle(
        force_market_open=True,
        candle_fetcher=lambda _t: _breakout_df(),
        option_chain_fetcher=lambda _t: _verified_chain(ltp=150.0),
        vix_fetcher=lambda: 13.5,
        now_utc_override=now_open,
    )
    assert res_rej["executed"] is False
    status = get_scheduler_status()
    assert status["rejected_signals_count"] >= 1
    assert "RISK_BUDGET_OR_CAPITAL_EXCEEDED" in status["recent_rejections"][0]["reasons"]

    s = Session()
    warn_logs = s.query(SystemLog).filter(SystemLog.module == "auto_trader", SystemLog.level == "WARN").count()
    s.close()
    assert warn_logs >= 1


def test_auto_trader_full_lifecycle_entry_monitor_and_eod_exit(test_db_engine, monkeypatch):
    """End-to-end automated cycle test using verified option chain fixture (NO Black-Scholes proxy)."""
    Session = sessionmaker(bind=test_db_engine, autoflush=False, autocommit=False, expire_on_commit=False)
    s = Session()
    seed_database(s)
    set_setting(s, "max_risk_per_trade_inr", 2000.0, "RISK")
    set_setting(s, "max_daily_loss_inr", 4000.0, "RISK")
    inst = s.query(Instrument).filter(Instrument.symbol == "NIFTY").first()
    inst.lot_size = 75
    s.commit()
    s.close()

    monkeypatch.setattr(loop_mod, "SessionLocal", Session)

    morning = datetime(2026, 12, 21, 5, 0, tzinfo=timezone.utc)  # 10:30 IST
    enter_res = run_single_auto_cycle(
        force_market_open=True,
        candle_fetcher=lambda _t: _breakout_df(),
        option_chain_fetcher=lambda _t: _verified_chain(ltp=120.0),
        vix_fetcher=lambda: 13.5,
        now_utc_override=morning,
    )
    assert enter_res["executed"] is True and enter_res["decision"] == "ENTERED"

    # Next cycle at 15:16 IST automatically closes using actual option chain quote!
    eod = datetime(2026, 12, 21, 9, 46, tzinfo=timezone.utc)  # 15:16 IST
    close_res = run_single_auto_cycle(
        force_market_open=True,
        candle_fetcher=lambda _t: _breakout_df(),
        option_chain_fetcher=lambda _t: _verified_chain(ltp=132.0),
        vix_fetcher=lambda: 13.5,
        now_utc_override=eod,
    )
    assert close_res["executed"] is True
    assert close_res["detail"]["exit_reason"] == "EOD_SQUAREOFF"

    s = Session()
    assert s.query(Position).filter(Position.mode == "DEMO", Position.status == "OPEN").count() == 0
    assert s.query(Trade).filter(Trade.mode == "DEMO").count() == 1
    s.close()
