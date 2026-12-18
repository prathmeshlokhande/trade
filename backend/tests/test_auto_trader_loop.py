"""Tests for automatic Monday PAPER/DEMO background scheduler safety invariants."""

import pandas as pd
from backend.app.engines.auto_trader_loop import get_scheduler_status, run_single_auto_cycle


def test_auto_trader_status_never_enables_live(client):
    res = client.get("/api/v1/demo/auto-status")
    assert res.status_code == 200
    body = res.json()
    assert body["live_trading_enabled"] is False
    assert body["timezone"] == "Asia/Kolkata"


def test_auto_trader_respects_kill_switch_and_handles_feed_failure(test_db_engine, monkeypatch):
    from sqlalchemy.orm import sessionmaker
    from backend.app.db.seed import seed_database
    from backend.app.services.risk_service import set_setting
    import backend.app.engines.auto_trader_loop as loop_mod

    Session = sessionmaker(bind=test_db_engine, autoflush=False, autocommit=False, expire_on_commit=False)
    s = Session()
    seed_database(s)
    set_setting(s, "kill_switch_active", True, "RISK")
    s.commit()
    s.close()

    monkeypatch.setattr(loop_mod, "SessionLocal", Session)

    # Kill switch halts even if market is open
    res_ks = run_single_auto_cycle(force_market_open=True, candle_fetcher=lambda _t: pd.DataFrame(), vix_fetcher=lambda: 13.5)
    assert res_ks["decision"] == "KILL_SWITCH_ACTIVE" and res_ks["executed"] is False

    # Reset kill switch -> failing feed skips cleanly (no fake candles!)
    s = Session()
    set_setting(s, "kill_switch_active", False, "RISK")
    s.commit()
    s.close()

    def boom(_t):
        raise RuntimeError("yahoo offline")

    res_err = run_single_auto_cycle(force_market_open=True, candle_fetcher=boom, vix_fetcher=lambda: 13.5)
    assert res_err["executed"] is False
    assert "yahoo offline" in get_scheduler_status()["last_error"]
