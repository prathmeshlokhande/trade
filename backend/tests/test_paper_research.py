"""Comprehensive automated tests for isolated UNRESTRICTED PAPER_RESEARCH mode & dynamic exit engine."""

from datetime import datetime, timezone
import pytest

from backend.app.db.models import CapitalLedger, Instrument, Position, Trade
from backend.app.engines.dynamic_exits import EXIT_METHODS, compare_dynamic_exit_methods, compute_next_trailing_stop, evaluate_dynamic_exit
from backend.app.engines.paper_research import (
    assert_not_live,
    get_research_config,
    get_research_dashboard,
    submit_research_entry,
    tick_research_position,
)


def test_paper_research_cannot_place_live_orders_or_reuse_settings(client, db_session):
    with pytest.raises(PermissionError):
        assert_not_live("LIVE")

    # Direct API attempt with requested_mode="LIVE" returns HTTP 403!
    res = client.post(
        "/api/v1/paper-research/enter",
        json={
            "symbol": "NIFTY",
            "option_type": "CE",
            "strike": 25700,
            "expiry_date": "2026-12-31",
            "entry_price": 120.0,
            "technical_stop_loss": 100.0,
            "bid": 119.5,
            "ask": 120.5,
            "requested_mode": "LIVE",
        },
    )
    assert res.status_code == 403
    assert get_research_config()["live_trading_enabled"] is False
    assert client.get("/api/v1/system/health").json()["live_trading_enabled"] is False


def test_no_250_risk_or_500_daily_loss_rejection_and_5_trades_boundary(db_session):
    inst = db_session.query(Instrument).filter(Instrument.symbol == "SENSEX").first()
    inst.lot_size = 20
    db_session.commit()

    morning = datetime(2026, 12, 23, 4, 30, 0, tzinfo=timezone.utc)  # 10:00 IST
    eod = datetime(2026, 12, 23, 9, 46, 0, tzinfo=timezone.utc)  # 15:16 IST

    # Each trade has ~INR 1,000+ planned loss (> INR 250 conservative cap!) -> MUST BE ALLOWED in PAPER_RESEARCH!
    for i in range(5):
        entry = submit_research_entry(
            db_session,
            symbol="SENSEX",
            option_type="CE" if i % 2 == 0 else "PE",
            strike=84000,
            expiry_date="2026-12-31",
            entry_price=500.0,
            technical_stop_loss=440.0,  # INR 1,200 risk >> INR 250!
            bid=499.5,
            ask=500.5,
            strategy_code="ORB",
            idempotency_key=f"PRES-BOUND-{i}",
            now_utc=morning,
        )
        assert entry["accepted"] is True, entry

        # Duplicate idempotency key returns duplicate=True (no extra order!)
        dup = submit_research_entry(
            db_session,
            symbol="SENSEX",
            option_type="CE",
            strike=84000,
            expiry_date="2026-12-31",
            entry_price=500.0,
            technical_stop_loss=440.0,
            bid=499.5,
            ask=500.5,
            idempotency_key=f"PRES-BOUND-{i}",
            now_utc=morning,
        )
        assert dup["accepted"] is True and dup["duplicate"] is True

        # Second simultaneous position MUST be blocked
        sim = submit_research_entry(
            db_session,
            symbol="SENSEX",
            option_type="CE",
            strike=84100,
            expiry_date="2026-12-31",
            entry_price=500.0,
            technical_stop_loss=440.0,
            bid=499.5,
            ask=500.5,
            now_utc=morning,
        )
        assert not sim["accepted"] and "MAX_SIMULTANEOUS_POSITIONS" in sim["rejection_reasons"]

        # Trigger heavy loss (> INR 500 daily loss!) on trade 0, 1, 2 to verify NO daily loss cap rejection!
        closed = tick_research_position(db_session, entry["position_id"], 430.0, now_utc=morning if i < 4 else eod)
        assert closed["action"] == "CLOSED"

    # 6th trade same day MUST be blocked by MAX_TRADES_PER_DAY_5!
    sixth = submit_research_entry(
        db_session,
        symbol="SENSEX",
        option_type="CE",
        strike=84000,
        expiry_date="2026-12-31",
        entry_price=500.0,
        technical_stop_loss=440.0,
        bid=499.5,
        ask=500.5,
        now_utc=morning,
    )
    assert not sixth["accepted"] and "MAX_TRADES_PER_DAY_5" in sixth["rejection_reasons"]

    # Conservative PAPER ledger MUST remain completely isolated & untouched!
    paper_rows = db_session.query(CapitalLedger).filter(CapitalLedger.mode == "PAPER").all()
    assert len(paper_rows) == 1 and paper_rows[0].balance_after == 25000.0
    assert db_session.query(Trade).filter(Trade.mode == "PAPER_RESEARCH").count() == 5


def test_dynamic_trailing_stops_monotonic_and_run_past_fixed_target():
    for method in EXIT_METHODS:
        sl = compute_next_trailing_stop(
            method=method,
            entry_price=100.0,
            initial_stop=90.0,
            current_stop=90.0,
            current_price=135.0,
            peak_price=140.0,
            atr_option=6.0,
            swing_low=122.0,
            breakeven_cushion_pts=2.0,
        )
        assert sl >= 90.0  # Never loosens below initial SL
        # On pullback from peak 140 -> 130, SL must NEVER drop below previous SL!
        sl2 = compute_next_trailing_stop(
            method=method,
            entry_price=100.0,
            initial_stop=90.0,
            current_stop=sl,
            current_price=125.0,
            peak_price=140.0,
            atr_option=6.0,
            swing_low=115.0,
            breakeven_cushion_pts=2.0,
        )
        assert sl2 >= sl

    # Trend reversal exit triggers cleanly in TREND_REVERSAL mode
    rev = evaluate_dynamic_exit(
        method="TREND_REVERSAL",
        entry_price=100.0,
        initial_stop=90.0,
        current_stop=90.0,
        current_price=130.0,
        peak_price=138.0,
        atr_option=5.0,
        trend_reversed=True,
    )
    assert rev["action"] == "EXIT" and rev["exit_reason"] == "TREND_REVERSAL_EXIT"

    # Compare all 5 dynamic exit methods on identical paths
    paths = [
        {"prices": [100, 108, 118, 130, 145, 138, 130], "initial_stop": 92, "quantity": 25, "atr_option": 5.0, "reversal_bars": [5]},
        {"prices": [100, 96, 91, 90, 94], "initial_stop": 92, "quantity": 25, "atr_option": 4.0, "reversal_bars": []},
        {"prices": [100, 110, 125, 140, 155, 160], "initial_stop": 92, "quantity": 25, "atr_option": 5.0, "reversal_bars": []},
    ]
    ranking = compare_dynamic_exit_methods(entry_paths=paths, initial_capital=25000.0)
    assert len(ranking) == 5
    assert ranking[0]["oos_net_profit"] >= ranking[-1]["oos_net_profit"]


def test_research_dashboard_and_exit_comparison_api(client):
    d = client.get("/api/v1/paper-research/dashboard")
    assert d.status_code == 200
    assert d.json()["config"]["mode"] == "PAPER_RESEARCH"
    assert d.json()["config"]["max_risk_per_trade_inr"] is None
    assert d.json()["config"]["max_daily_loss_inr"] is None
    assert d.json()["config"]["max_trades_per_day"] == 5

    c = client.get("/api/v1/paper-research/exit-comparison")
    assert c.status_code == 200
    assert len(c.json()["rankings"]) == 5
