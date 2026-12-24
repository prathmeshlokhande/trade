"""M9-M10 Property-based (Hypothesis), security, calendar, failure-injection & regression tests."""

from datetime import date, datetime, timezone
from hypothesis import given, settings, strategies as st
import pandas as pd
import pytest

from backend.app.db.models import Instrument, Position
from backend.app.engines.charges import calculate_option_round_trip_charges
from backend.app.engines.exit_research import compare_exit_methods
from backend.app.engines.market_calendar import is_market_open_ist, is_trading_day, validate_expiry_date
from backend.app.engines.ml_research import run_chronological_ml_benchmarks
from backend.app.engines.paper_trading import submit_paper_entry
from backend.app.engines.position_sizing import size_option_buy_position
from backend.app.engines.strategy_selector import select_best_decision
import numpy as np


@settings(max_examples=40, deadline=None)
@given(
    entry=st.floats(min_value=10.0, max_value=500.0, allow_nan=False, allow_infinity=False),
    exit_p=st.floats(min_value=1.0, max_value=600.0, allow_nan=False, allow_infinity=False),
    qty=st.integers(min_value=1, max_value=300),
)
def test_property_charges_non_negative_and_no_double_count(entry, exit_p, qty):
    with_est = calculate_option_round_trip_charges(entry, exit_p, qty, "NSE", prices_include_spread_slippage=False)
    no_double = calculate_option_round_trip_charges(entry, exit_p, qty, "NSE", prices_include_spread_slippage=True)
    assert with_est["total_all_in_cost"] >= with_est["statutory_and_brokerage"] >= 0
    assert no_double["spread_cost"] == 0.0 and no_double["slippage_cost"] == 0.0
    assert with_est["total_all_in_cost"] >= no_double["total_all_in_cost"]


@settings(max_examples=40, deadline=None)
@given(
    entry=st.floats(min_value=20.0, max_value=200.0, allow_nan=False, allow_infinity=False),
    sl_frac=st.floats(min_value=0.05, max_value=0.3, allow_nan=False, allow_infinity=False),
    lot_size=st.sampled_from([15, 20, 25, 30, 50, 75]),
)
def test_property_sizing_never_exceeds_risk_budget(entry, sl_frac, lot_size):
    sl = round(entry * (1.0 - sl_frac), 2)
    tp = round(entry * (1.0 + sl_frac * 2.5), 2)
    res = size_option_buy_position(entry, sl, tp, lot_size=lot_size, available_capital=25000.0, max_risk_inr=250.0)
    if res["decision"] == "APPROVED":
        assert res["quantity"] % lot_size == 0
        assert res["planned_loss_inr"] <= 250.0
        assert res["deployed_capital"] <= 25000.0
    else:
        assert res["quantity"] == 0


def test_m9_unverified_lot_size_blocked_when_required():
    res = size_option_buy_position(100.0, 95.0, 120.0, lot_size=25, available_capital=25000.0, lot_size_verified=False, require_verified_lot_size=True)
    assert res["decision"] == "NO TRADE" and "unverified" in res["reason"].lower()


def test_m9_partial_exit_respects_whole_lots():
    res_one = compare_exit_methods([[100, 110, 125]], lot_size=75, num_lots=1)
    assert "Infeasible" in res_one["PARTIAL_50_AT_1R"]["feasible_note"]
    res_two = compare_exit_methods([[100, 110, 125]], lot_size=75, num_lots=2)
    assert res_two["PARTIAL_50_AT_1R"]["feasible_note"] == "Feasible"


def test_m9_disabled_and_unvalidated_strategies_never_signal():
    df = pd.DataFrame({"open": [24000 + i for i in range(60)], "high": [24008 + i for i in range(60)], "low": [23992 + i for i in range(60)], "close": [24004 + i for i in range(60)], "volume": [10000] * 60})
    blocked = select_best_decision(df, enabled_strategies=set(), validated_strategies=set(), require_enabled_and_validated=True)
    assert blocked["decision"] == "NO TRADE"
    assert all(r["reason"] == "STRATEGY_DISABLED" for r in blocked["rejected_alternatives"])


def test_m9_market_calendar_kolkata_and_holidays():
    assert is_trading_day(date(2026, 12, 18)) is True  # Friday
    assert is_trading_day(date(2026, 12, 19)) is False  # Saturday
    assert is_trading_day(date(2026, 1, 26)) is False  # Republic Day
    assert is_market_open_ist(datetime(2026, 12, 18, 4, 30, tzinfo=timezone.utc)) is True  # 10:00 IST
    assert is_market_open_ist(datetime(2026, 12, 18, 10, 30, tzinfo=timezone.utc)) is False  # 16:00 IST
    assert validate_expiry_date("2020-01-01", as_of=date(2026, 12, 18))["valid"] is False
    assert validate_expiry_date("2026-12-19", as_of=date(2026, 12, 18))["valid"] is False  # Saturday
    assert validate_expiry_date("bad-date")["valid"] is False


def test_m9_logistic_regression_converges_without_warning():
    rng = np.random.default_rng(1)
    X = rng.normal(size=(90, 4))
    y = (X[:, 0] > 0).astype(int)
    import warnings
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        res = run_chronological_ml_benchmarks(X, y)
    assert res["status"] == "COMPLETED_OFFLINE"
    assert not any("iprint" in str(w.message) for w in caught)


def test_m9_restart_preserves_daily_counters_and_unified_gates(client, db_session):
    inst = db_session.query(Instrument).filter(Instrument.symbol == "NIFTY").first()
    inst.lot_size = 25
    db_session.commit()
    res = submit_paper_entry(db_session, symbol="NIFTY", option_type="CE", strike=24150, expiry_date="2026-12-24", entry_price=100.0, stop_loss_price=95.0, target_price=125.0, bid=99.75, ask=100.25)
    assert res["accepted"] is True
    # Simulate restart by querying DB fresh: open position blocks second simultaneous entry
    assert db_session.query(Position).filter(Position.status == "OPEN").count() == 1
    res2 = submit_paper_entry(db_session, symbol="NIFTY", option_type="CE", strike=24200, expiry_date="2026-12-24", entry_price=100.0, stop_loss_price=95.0, target_price=125.0, bid=99.75, ask=100.25)
    assert not res2["accepted"] and "MAX_SIMULTANEOUS_POSITIONS" in res2["rejection_reasons"]

    # Unified gate count: both /live-readiness and /engines/health-detail expose 10 gates
    lr = client.get("/api/v1/trading/live-readiness").json()
    hd = client.get("/api/v1/engines/health-detail").json()
    assert lr["release_gates_total"] == hd["release_gates_total"] == 10
    assert lr["locked"] is True


def test_m11_m12_api_wizard_diagnostics_csv_leaderboard_auto_paper(client):
    wiz = client.get("/api/v1/m11-m12/broker-wizard")
    assert wiz.status_code == 200 and len(wiz.json()["brokers"]) == 3
    diag = client.get("/api/v1/m11-m12/diagnostics")
    assert diag.status_code == 200 and diag.json()["timezone"] == "Asia/Kolkata"

    imp = client.post(
        "/api/v1/m11-m12/import-csv",
        json={
            "symbol": "NIFTY",
            "timeframe": "5m",
            "expected_lot_size": 75,
            "csv_content": "timestamp,open,high,low,close,volume,lot_size\n1700000000,100,105,99,104,500,75\n1700000300,100,105,99,104,500,30\n1700000000,100,105,99,104,500,75",
        },
    )
    assert imp.status_code == 200
    assert imp.json()["valid_rows"] == 1 and imp.json()["rejected_rows"] == 2
    assert imp.json()["ready_for_verified_backtest"] is False

    lb = client.get("/api/v1/m11-m12/leaderboard").json()
    assert len(lb["items"]) == 1
    assert lb["items"][0]["code"] == "EMA50_ENGULFING"
    assert all(i["validation_status"] == "UNVALIDATED_INSUFFICIENT_DATA" for i in lb["items"])

    cycle = client.post("/api/v1/m11-m12/paper-auto/cycle").json()
    assert cycle["decision"] == "NO TRADE" and cycle["executed"] is False
    assert "VERIFIED_LIVE_DATA_UNAVAILABLE" in cycle["reasons"]
