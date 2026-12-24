"""Tests for statutory charges, position sizing, signal validation, OMS FSM, paper trading & migrations."""

from datetime import datetime, timezone
import pytest

from backend.app.db.migrations import run_migrations
from backend.app.db.models import Instrument, Position, Trade
from backend.app.engines.charges import calculate_option_round_trip_charges
from backend.app.engines.oms import (
    InvalidOrderTransitionError,
    can_retry_order,
    create_idempotent_order,
    recover_open_orders,
    transition_order,
)
from backend.app.engines.paper_trading import process_paper_price_tick, submit_paper_entry
from backend.app.engines.position_sizing import size_option_buy_position
from backend.app.engines.signal_validation import validate_trade_setup


def test_transaction_cost_engine_nse_and_bse():
    nse = calculate_option_round_trip_charges(100.0, 94.0, 25, exchange="NSE", half_spread_points=0.25)
    bse = calculate_option_round_trip_charges(100.0, 94.0, 25, exchange="BSE", half_spread_points=0.25)
    assert nse["brokerage"] == 40.0
    assert nse["stt"] > 0 and nse["gst"] > 0 and nse["stamp_duty"] > 0
    assert nse["total_all_in_cost"] > nse["statutory_and_brokerage"]
    assert nse["breakeven_points"] > 0
    assert bse["exchange_txn"] != nse["exchange_txn"]


def test_position_sizing_never_shrinks_stop_loss():
    over_budget = size_option_buy_position(120.0, 114.0, 140.0, lot_size=75, available_capital=25000.0, max_risk_inr=250.0)
    assert over_budget["decision"] == "NO TRADE"
    assert over_budget["lots"] == 0 and over_budget["quantity"] == 0

    ok = size_option_buy_position(100.0, 94.0, 120.0, lot_size=25, available_capital=25000.0, max_risk_inr=250.0)
    assert ok["decision"] == "APPROVED"
    assert ok["quantity"] % 25 == 0
    assert ok["planned_loss_inr"] <= 250.0
    assert ok["net_risk_reward_ratio"] >= 1.5


def test_signal_validation_rejections_and_approval():
    bad = validate_trade_setup(
        mode="LIVE",
        data_source="SIMULATED",
        is_live_data=False,
        kill_switch_active=False,
        option_type="CE",
        entry_price=100.0,
        stop_loss_price=94.0,
        target_price=106.0,
        bid=90.0,
        ask=110.0,
        volume=100,
        open_interest=500,
        lot_size=25,
        available_capital=25000.0,
        max_risk_inr=250.0,
        min_net_rr=2.0,
        daily_loss_so_far=0.0,
        max_daily_loss_inr=500.0,
        trades_today=0,
        max_trades_per_day=2,
        open_positions_count=0,
        max_simultaneous_positions=1,
        signal_score=0.4,
        conflicting_signals=True,
    )
    assert not bad["approved"]
    assert "SIMULATED_DATA_FORBIDDEN_IN_LIVE" in bad["rejection_reasons"]
    assert "CONFLICTING_SIGNALS" in bad["rejection_reasons"]
    assert "WEAK_SIGNAL_SCORE" in bad["rejection_reasons"]
    assert "ILLIQUID_OPTION_CONTRACT" in bad["rejection_reasons"]
    assert "WIDE_BID_ASK_SPREAD" in bad["rejection_reasons"]

    good = validate_trade_setup(
        mode="PAPER",
        data_source="SIMULATED",
        is_live_data=False,
        kill_switch_active=False,
        option_type="CE",
        entry_price=100.0,
        stop_loss_price=95.0,
        target_price=125.0,
        bid=99.75,
        ask=100.25,
        volume=25000,
        open_interest=150000,
        lot_size=25,
        available_capital=25000.0,
        max_risk_inr=250.0,
        min_net_rr=2.0,
        daily_loss_so_far=0.0,
        max_daily_loss_inr=500.0,
        trades_today=0,
        max_trades_per_day=2,
        open_positions_count=0,
        max_simultaneous_positions=1,
        signal_score=0.82,
    )
    assert good["approved"] and good["decision"] == "APPROVED"


def test_oms_fsm_idempotency_and_unknown_status_safety(db_session):
    inst = db_session.query(Instrument).filter(Instrument.symbol == "NIFTY").first()
    o1, created1 = create_idempotent_order(
        db_session,
        idempotency_key="IDEM-001",
        instrument_id=inst.id,
        trading_symbol="NIFTY TEST CE",
        side="BUY",
        quantity=75,
        lot_size=75,
        price=100.0,
    )
    o2, created2 = create_idempotent_order(
        db_session,
        idempotency_key="IDEM-001",
        instrument_id=inst.id,
        trading_symbol="NIFTY TEST CE",
        side="BUY",
        quantity=75,
        lot_size=75,
        price=100.0,
    )
    assert created1 is True
    assert created2 is False
    assert o1.id == o2.id

    transition_order(db_session, o1, "SUBMITTED", broker_order_id="MOCK-1")
    transition_order(db_session, o1, "PARTIAL_FILL")
    transition_order(db_session, o1, "UNKNOWN")
    assert can_retry_order(o1.status) is False

    rec = recover_open_orders(db_session)
    assert len(rec["unknown_requires_reconciliation"]) == 1

    transition_order(db_session, o1, "FILLED")
    with pytest.raises(InvalidOrderTransitionError):
        transition_order(db_session, o1, "SUBMITTED")


def test_paper_trading_full_lifecycle_and_guards(db_session):
    # Use lot_size=25 fixture so INR 250 planned risk accommodates clean paper trade test.
    inst = db_session.query(Instrument).filter(Instrument.symbol == "NIFTY").first()
    inst.lot_size = 25
    db_session.commit()

    morning = datetime(2026, 12, 18, 4, 30, 0, tzinfo=timezone.utc)  # 10:00 IST
    eod = datetime(2026, 12, 18, 9, 46, 0, tzinfo=timezone.utc)  # 15:16 IST

    # Trade 1: Entry -> break-even update at +1R -> Target hit
    entry1 = submit_paper_entry(
        db_session,
        symbol="NIFTY",
        option_type="CE",
        strike=24150,
        expiry_date="2026-12-24",
        entry_price=100.0,
        stop_loss_price=95.0,
        target_price=125.0,
        bid=99.75,
        ask=100.25,
        now_utc=morning,
    )
    assert entry1["accepted"] is True
    pos_id = entry1["position_id"]

    # Simultaneous position blocked
    blocked_sim = submit_paper_entry(
        db_session,
        symbol="NIFTY",
        option_type="CE",
        strike=24200,
        expiry_date="2026-12-24",
        entry_price=100.0,
        stop_loss_price=95.0,
        target_price=125.0,
        bid=99.75,
        ask=100.25,
        now_utc=morning,
    )
    assert not blocked_sim["accepted"] and "MAX_SIMULTANEOUS_POSITIONS" in blocked_sim["rejection_reasons"]

    # Move +1R (105) -> SL shifts to break-even (100)
    tick1 = process_paper_price_tick(db_session, pos_id, 106.0, now_utc=morning)
    assert tick1["action"] == "TRAILING_UPDATED" and tick1["effective_sl"] == 100.0

    # Hit target
    tick2 = process_paper_price_tick(db_session, pos_id, 126.0, now_utc=morning)
    assert tick2["action"] == "CLOSED" and tick2["exit_reason"] == "TARGET_HIT"
    assert tick2["net_pnl"] > 0

    # Trade 2: EOD square-off
    entry2 = submit_paper_entry(
        db_session,
        symbol="NIFTY",
        option_type="PE",
        strike=24100,
        expiry_date="2026-12-24",
        entry_price=100.0,
        stop_loss_price=95.0,
        target_price=125.0,
        bid=99.75,
        ask=100.25,
        now_utc=morning,
    )
    assert entry2["accepted"] is True
    tick_eod = process_paper_price_tick(db_session, entry2["position_id"], 102.0, now_utc=eod)
    assert tick_eod["action"] == "CLOSED" and tick_eod["exit_reason"] == "EOD_SQUAREOFF"

    # Trade 3 same day blocked (max 2 trades/day)
    entry3 = submit_paper_entry(
        db_session,
        symbol="NIFTY",
        option_type="CE",
        strike=24150,
        expiry_date="2026-12-24",
        entry_price=100.0,
        stop_loss_price=95.0,
        target_price=125.0,
        bid=99.75,
        ask=100.25,
        now_utc=morning,
    )
    assert not entry3["accepted"] and "MAX_TRADES_PER_DAY" in entry3["rejection_reasons"]
    assert db_session.query(Position).filter(Position.status == "OPEN").count() == 0
    assert db_session.query(Trade).count() == 2


def test_schema_migrations_idempotent(test_db_engine):
    first = run_migrations(test_db_engine)
    second = run_migrations(test_db_engine)
    assert len(first) == 3
    assert "003_position_live_telemetry" in first
    assert second == []


def test_engine_api_endpoints(client):
    calc = client.post(
        "/api/v1/engines/risk-calculator",
        json={
            "entry_price": 100.0,
            "stop_loss_price": 94.0,
            "target_price": 120.0,
            "lot_size": 75,
            "available_capital": 25000.0,
            "max_risk_inr": 250.0,
            "exchange": "NSE",
            "half_spread_points": 0.25,
        },
    )
    assert calc.status_code == 200
    assert calc.json()["sizing"]["decision"] == "NO TRADE"

    hd = client.get("/api/v1/engines/health-detail")
    assert hd.status_code == 200
    body = hd.json()
    assert body["live_trading_enabled"] is False
    assert body["release_gates_total"] == 10
    assert body["release_gates_passed"] == 0

    candles = client.get("/api/v1/market/candles?symbol=NIFTY&timeframe=5m&limit=60").json()
    assert candles["status"] in ("DATA UNAVAILABLE", "DISCONNECTED")
    assert candles["candles"] == []
    assert candles["overlays"] is None

    chain = client.get("/api/v1/market/option-chain?symbol=NIFTY").json()
    assert chain["status"] in ("DATA UNAVAILABLE", "DISCONNECTED")
    assert chain["rows"] == []
    assert chain["analytics"] is None
    assert "NO VERIFIED OPTION DATA" in chain["disclaimer"]
