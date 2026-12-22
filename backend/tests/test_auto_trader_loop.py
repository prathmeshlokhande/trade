"""Tests for automatic Monday PAPER/DEMO scheduler: heartbeat, rejections, full auto lifecycle & crash recovery."""

from datetime import datetime, timezone
import pandas as pd
from sqlalchemy.orm import sessionmaker

from backend.app.db.models import Instrument, Position, SystemLog, Trade
from backend.app.db.seed import seed_database
import backend.app.engines.auto_trader_loop as loop_mod
from backend.app.engines.auto_trader_loop import get_scheduler_status, run_single_auto_cycle
from backend.app.services.risk_service import set_setting


def _breakout_df(base: float = 83900.0, jump: float = 400.0) -> pd.DataFrame:
    rows = []
    start_ts = int(datetime(2026, 12, 21, 3, 45, tzinfo=timezone.utc).timestamp())
    for i in range(60):
        px = base if i < 59 else base + jump
        rows.append(
            {
                "timestamp": start_ts + i * 300,
                "open": px - 5.0,
                "high": px + 15.0,
                "low": px - 15.0,
                "close": px,
                "volume": 10000,
            }
        )
    return pd.DataFrame(rows)


def test_auto_trader_status_never_enables_live(client):
    res = client.get("/api/v1/demo/auto-status")
    assert res.status_code == 200
    body = res.json()
    assert body["live_trading_enabled"] is False
    assert body["timezone"] == "Asia/Kolkata"
    assert "last_successful_cycle_ist" in body
    assert "next_cycle_ist" in body
    assert "recent_rejections" in body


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

    # 1. Kill switch halts even if market is open
    res_ks = run_single_auto_cycle(force_market_open=True, candle_fetcher=lambda _t: pd.DataFrame(), vix_fetcher=lambda: 13.5)
    assert res_ks["decision"] == "KILL_SWITCH_ACTIVE" and res_ks["executed"] is False

    # 2. Reset kill switch -> failing feed logs error cleanly & skips cycle (no fake candles)
    s = Session()
    set_setting(s, "kill_switch_active", False, "RISK")
    s.commit()
    s.close()

    def boom(_t):
        raise RuntimeError("yahoo offline")

    res_err = run_single_auto_cycle(force_market_open=True, candle_fetcher=boom, vix_fetcher=lambda: 13.5)
    assert res_err["executed"] is False
    assert "yahoo offline" in get_scheduler_status()["last_error"]

    # 3. Breakout signal with strict INR 250 budget -> rejected with full telemetry + system_log persisted
    now_open = datetime(2026, 12, 21, 5, 0, tzinfo=timezone.utc)  # 10:30 IST
    res_rej = run_single_auto_cycle(
        force_market_open=True,
        candle_fetcher=lambda _t: _breakout_df(base=83900.0, jump=450.0),
        vix_fetcher=lambda: 13.5,
        now_utc_override=now_open,
    )
    assert res_rej["executed"] is False
    status = get_scheduler_status()
    assert status["rejected_signals_count"] >= 1
    assert len(status["recent_rejections"]) >= 1
    assert "RISK_BUDGET_OR_CAPITAL_EXCEEDED" in status["recent_rejections"][0]["reasons"]
    assert status["last_successful_cycle_ist"] is not None
    assert status["next_cycle_ist"] is not None

    s = Session()
    warn_logs = s.query(SystemLog).filter(SystemLog.module == "auto_trader", SystemLog.level == "WARN").count()
    s.close()
    assert warn_logs >= 1


def test_auto_trader_full_lifecycle_entry_monitor_and_eod_exit(test_db_engine, monkeypatch):
    """End-to-end automated cycle test (using small test fixture risk cap=1500 so 1 lot fits cleanly)."""
    Session = sessionmaker(bind=test_db_engine, autoflush=False, autocommit=False, expire_on_commit=False)
    s = Session()
    seed_database(s)
    # Test fixture ONLY: widen risk cap + verify DB auto entry -> auto monitor -> auto EOD exit!
    set_setting(s, "max_risk_per_trade_inr", 1500.0, "RISK")
    set_setting(s, "max_daily_loss_inr", 3000.0, "RISK")
    inst = s.query(Instrument).filter(Instrument.symbol == "SENSEX").first()
    inst.lot_size = 20
    s.commit()
    s.close()

    monkeypatch.setattr(loop_mod, "SessionLocal", Session)

    morning = datetime(2026, 12, 21, 5, 0, tzinfo=timezone.utc)  # 10:30 IST
    enter_res = run_single_auto_cycle(
        force_market_open=True,
        candle_fetcher=lambda _t: _breakout_df(base=83900.0, jump=450.0),
        vix_fetcher=lambda: 13.5,
        now_utc_override=morning,
    )
    assert enter_res["executed"] is True and enter_res["decision"] == "ENTERED"

    # Next cycle at 15:16 IST automatically closes the open position at EOD without manual action!
    eod = datetime(2026, 12, 21, 9, 46, tzinfo=timezone.utc)  # 15:16 IST
    close_res = run_single_auto_cycle(
        force_market_open=True,
        candle_fetcher=lambda _t: _breakout_df(base=83900.0, jump=500.0),
        vix_fetcher=lambda: 13.5,
        now_utc_override=eod,
    )
    assert close_res["executed"] is True
    assert close_res["detail"]["exit_reason"] == "EOD_SQUAREOFF"

    s = Session()
    assert s.query(Position).filter(Position.mode == "DEMO", Position.status == "OPEN").count() == 0
    assert s.query(Trade).filter(Trade.mode == "DEMO").count() == 1
    s.close()
