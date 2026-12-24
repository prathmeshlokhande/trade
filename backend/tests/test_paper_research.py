"""Comprehensive automated tests for SIGNAL-BASED UNLIMITED PAPER_RESEARCH mode & dynamic exits."""

from datetime import datetime, timezone
import pandas as pd
import pytest
from sqlalchemy.orm import sessionmaker

from backend.app.db.models import CapitalLedger, Instrument, Position, Trade
from backend.app.db.seed import seed_database
import backend.app.engines.auto_trader_loop as loop_mod
from backend.app.engines.auto_trader_loop import run_single_auto_cycle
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
    cfg = get_research_config()
    assert cfg["live_trading_enabled"] is False
    assert cfg["max_trades_per_day"] is None
    assert cfg["signal_based_unlimited"] is True
    assert client.get("/api/v1/system/health").json()["live_trading_enabled"] is False


def test_unlimited_sequential_trades_over_five_and_duplicate_candle_protection(db_session):
    inst = db_session.query(Instrument).filter(Instrument.symbol == "SENSEX").first()
    inst.lot_size = 20
    db_session.commit()

    morning = datetime(2026, 12, 23, 4, 30, 0, tzinfo=timezone.utc)  # 10:00 IST
    base_bar = int(morning.timestamp())

    # Take 7 SEQUENTIAL trades in the same day (> old 5/day cap!) with large planned risk (> INR 250).
    for i in range(7):
        bar_ts = base_bar + i * 300  # Distinct fresh candle for each trade
        entry = submit_research_entry(
            db_session,
            symbol="SENSEX",
            option_type="CE" if i % 2 == 0 else "PE",
            strike=84000,
            expiry_date="2026-12-31",
            entry_price=400.0,
            technical_stop_loss=340.0,  # INR 1,200 risk >> INR 250 conservative cap
            bid=399.5,
            ask=400.5,
            strategy_code="ORB",
            data_source_label="UPSTOX_V2_REST",
            exchange_timestamp=morning,
            signal_bar_ts=bar_ts,
            now_utc=morning,
        )
        assert entry["accepted"] is True, entry

        # Duplicate signal on SAME candle MUST be rejected!
        dup = submit_research_entry(
            db_session,
            symbol="SENSEX",
            option_type="CE" if i % 2 == 0 else "PE",
            strike=84000,
            expiry_date="2026-12-31",
            entry_price=400.0,
            technical_stop_loss=340.0,
            bid=399.5,
            ask=400.5,
            strategy_code="ORB",
            data_source_label="UPSTOX_V2_REST",
            exchange_timestamp=morning,
            signal_bar_ts=bar_ts,
            now_utc=morning,
        )
        assert dup["accepted"] is False and dup["duplicate"] is True
        assert "DUPLICATE_SIGNAL_SAME_CANDLE" in dup["rejection_reasons"]

        # Second simultaneous position MUST still be blocked while open
        sim = submit_research_entry(
            db_session,
            symbol="SENSEX",
            option_type="CE",
            strike=84100,
            expiry_date="2026-12-31",
            entry_price=400.0,
            technical_stop_loss=340.0,
            bid=399.5,
            ask=400.5,
            data_source_label="UPSTOX_V2_REST",
            exchange_timestamp=morning,
            signal_bar_ts=bar_ts + 60,
            now_utc=morning,
        )
        assert not sim["accepted"] and "MAX_SIMULTANEOUS_POSITIONS" in sim["rejection_reasons"]

        # Alternate wins & losses; trailing stop never moves below initial stop (340.0)
        if i % 2 == 0:
            tk_up = tick_research_position(db_session, entry["position_id"], 460.0, now_utc=morning)
            assert tk_up["trailing_stop"] >= 340.0
            # Close below trailed stop (simulating reversal exit locking in profit)
            closed = tick_research_position(db_session, entry["position_id"], tk_up["trailing_stop"] - 1.0, now_utc=morning)
        else:
            closed = tick_research_position(db_session, entry["position_id"], 330.0, now_utc=morning)
        assert closed["action"] == "CLOSED"

    # Reject trade that exceeds available virtual capital (no negative cash!)
    too_big = submit_research_entry(
        db_session,
        symbol="SENSEX",
        option_type="CE",
        strike=84000,
        expiry_date="2026-12-31",
        entry_price=5000.0,  # 5000 * 20 = INR 1,00,000 >> 25,000
        technical_stop_loss=4500.0,
        bid=4999.0,
        ask=5001.0,
        data_source_label="UPSTOX_V2_REST",
        exchange_timestamp=morning,
        signal_bar_ts=base_bar + 9999,
        now_utc=morning,
    )
    assert not too_big["accepted"] and "INSUFFICIENT_VIRTUAL_CAPITAL" in too_big["rejection_reasons"]

    dash = get_research_dashboard(db_session)
    assert dash["metrics"]["total_trades"] == 7
    assert dash["metrics"]["current_capital"] >= 0.0
    assert dash["metrics"]["avg_net_per_trade"] is not None
    assert dash["metrics"]["worst_case_loss_exposure"] >= 0.0
    assert dash["config"]["max_trades_per_day"] is None

    # Conservative PAPER ledger MUST remain completely isolated & untouched!
    paper_rows = db_session.query(CapitalLedger).filter(CapitalLedger.mode == "PAPER").all()
    assert len(paper_rows) == 1 and paper_rows[0].balance_after == 25000.0


def test_zero_trades_when_no_qualifying_signals_and_auto_eod_exit(test_db_engine, monkeypatch):
    Session = sessionmaker(bind=test_db_engine, autoflush=False, autocommit=False, expire_on_commit=False)
    s = Session()
    seed_database(s)
    inst = s.query(Instrument).filter(Instrument.symbol == "NIFTY").first()
    inst.lot_size = 75
    s.commit()
    s.close()
    monkeypatch.setattr(loop_mod, "SessionLocal", Session)

    # Flat bars => zero qualifying signals => zero trades taken!
    start_ts = int(datetime(2026, 12, 21, 3, 45, tzinfo=timezone.utc).timestamp())
    flat_df = pd.DataFrame(
        [{"timestamp": start_ts + i * 300, "open": 24000.0, "high": 24001.0, "low": 23999.0, "close": 24000.0, "volume": 10000} for i in range(60)]
    )
    chain = {
        "status": "VERIFIED LIVE",
        "data_provider": "UPSTOX_V2_REST",
        "exchange_timestamp": "2026-12-21T05:00:00+00:00",
        "atm_strike": 24000.0,
        "expiry_date": "2026-12-24",
        "pcr_oi": 1.0,
        "rows": [{"strike": 24000.0, "expiry_date": "2026-12-24", "is_atm": True, "ce": {"ltp": 120.0, "bid": 119.5, "ask": 120.5, "volume": 50000, "oi": 150000}, "pe": {"ltp": 120.0, "bid": 119.5, "ask": 120.5, "volume": 50000, "oi": 150000}}],
    }
    morning = datetime(2026, 12, 21, 5, 0, tzinfo=timezone.utc)
    res_flat = run_single_auto_cycle(
        force_market_open=True,
        candle_fetcher=lambda _t: flat_df,
        option_chain_fetcher=lambda _t: chain,
        vix_fetcher=lambda: 13.5,
        now_utc_override=morning,
    )
    assert res_flat["executed"] is False
    s = Session()
    assert s.query(Trade).filter(Trade.mode == "PAPER_RESEARCH").count() == 0

    # Breakout (50 EMA Pullback + Bullish Engulfing) => PAPER_RESEARCH opens, then 15:16 IST auto EOD closes!
    bo_rows = []
    px = 24000.0
    for i in range(58):
        o = px
        c = px + 8.0
        bo_rows.append({"timestamp": start_ts + i * 300, "open": o, "high": c + 2.0, "low": o - 2.0, "close": c, "volume": 10000})
        px = c
    bo_rows.append({"timestamp": start_ts + 58 * 300, "open": px, "high": px + 2.0, "low": px - 14.0, "close": px - 12.0, "volume": 9000})
    bo_rows.append({"timestamp": start_ts + 59 * 300, "open": px - 13.0, "high": px + 6.0, "low": px - 15.0, "close": px + 5.0, "volume": 18000})
    bo_df = pd.DataFrame(bo_rows)
    s.close()
    res_bo = run_single_auto_cycle(
        force_market_open=True,
        candle_fetcher=lambda _t: bo_df,
        option_chain_fetcher=lambda _t: chain,
        vix_fetcher=lambda: 13.5,
        now_utc_override=morning,
    )
    assert res_bo["paper_research"]["accepted"] is True

    eod = datetime(2026, 12, 21, 9, 46, tzinfo=timezone.utc)  # 15:16 IST
    run_single_auto_cycle(
        force_market_open=True,
        candle_fetcher=lambda _t: bo_df,
        option_chain_fetcher=lambda _t: chain,
        vix_fetcher=lambda: 13.5,
        now_utc_override=eod,
    )
    s = Session()
    assert s.query(Position).filter(Position.mode == "PAPER_RESEARCH", Position.status == "OPEN").count() == 0
    closed_tr = s.query(Trade).filter(Trade.mode == "PAPER_RESEARCH").first()
    assert closed_tr is not None and closed_tr.strategy_code == "EMA50_ENGULFING"
    s.close()

    # After 15:15 IST, NO new entries may be opened!
    eod_blocked = run_single_auto_cycle(
        force_market_open=True,
        candle_fetcher=lambda _t: bo_df,
        option_chain_fetcher=lambda _t: chain,
        vix_fetcher=lambda: 13.5,
        now_utc_override=eod,
    )
    assert eod_blocked["decision"] == "EOD_ENTRY_CUTOFF_1515"
    assert eod_blocked["executed"] is False


def test_dynamic_trailing_stops_monotonic_and_exit_comparison():
    for method in EXIT_METHODS:
        sl = compute_next_trailing_stop(
            method=method, entry_price=100.0, initial_stop=90.0, current_stop=90.0,
            current_price=135.0, peak_price=140.0, atr_option=6.0, swing_low=122.0, breakeven_cushion_pts=2.0,
        )
        assert sl >= 90.0
        sl2 = compute_next_trailing_stop(
            method=method, entry_price=100.0, initial_stop=90.0, current_stop=sl,
            current_price=125.0, peak_price=140.0, atr_option=6.0, swing_low=115.0, breakeven_cushion_pts=2.0,
        )
        assert sl2 >= sl

    rev = evaluate_dynamic_exit(
        method="TREND_REVERSAL", entry_price=100.0, initial_stop=90.0, current_stop=90.0,
        current_price=130.0, peak_price=138.0, atr_option=5.0, trend_reversed=True,
    )
    assert rev["action"] == "EXIT" and rev["exit_reason"] == "TREND_REVERSAL_EXIT"

    paths = [
        {"prices": [100, 108, 118, 130, 145, 138, 130], "initial_stop": 92, "quantity": 25, "atr_option": 5.0, "reversal_bars": [5]},
        {"prices": [100, 96, 91, 90, 94], "initial_stop": 92, "quantity": 25, "atr_option": 4.0, "reversal_bars": []},
        {"prices": [100, 110, 125, 140, 155, 160], "initial_stop": 92, "quantity": 25, "atr_option": 5.0, "reversal_bars": []},
    ]
    ranking = compare_dynamic_exit_methods(entry_paths=paths, initial_capital=25000.0)
    assert len(ranking) == 5 and ranking[0]["oos_net_profit"] >= ranking[-1]["oos_net_profit"]


def test_research_dashboard_and_exit_comparison_api(client):
    d = client.get("/api/v1/paper-research/dashboard")
    assert d.status_code == 200
    assert d.json()["config"]["mode"] == "PAPER_RESEARCH"
    assert d.json()["config"]["max_risk_per_trade_inr"] is None
    assert d.json()["config"]["max_daily_loss_inr"] is None
    assert d.json()["config"]["max_trades_per_day"] is None
    assert d.json()["config"]["signal_based_unlimited"] is True

    c = client.get("/api/v1/paper-research/exit-comparison")
    assert c.status_code == 200
    assert len(c.json()["rankings"]) == 5
    assert c.json()["research_only"] is True
    assert c.json()["creates_paper_entries"] is False


def test_simulated_proxy_blocked_and_live_data_to_trailing_exit_workflow(client, db_session):
    # 1. API MUST reject SIMULATED_OPTION_PROXY & missing exchange timestamps with HTTP 422!
    bad_proxy = client.post(
        "/api/v1/paper-research/enter",
        json={
            "symbol": "NIFTY",
            "option_type": "CE",
            "strike": 24000,
            "expiry_date": "2026-12-31",
            "entry_price": 120.0,
            "technical_stop_loss": 100.0,
            "bid": 119.5,
            "ask": 120.5,
            "volume": 50000,
            "open_interest": 150000,
            "data_source_label": "SIMULATED_OPTION_PROXY",
        },
    )
    assert bad_proxy.status_code == 422
    assert bad_proxy.json()["detail"]["decision"] == "NO VERIFIED OPTION DATA"

    bad_no_ts = client.post(
        "/api/v1/paper-research/enter",
        json={
            "symbol": "NIFTY",
            "option_type": "CE",
            "strike": 24000,
            "expiry_date": "2026-12-31",
            "entry_price": 120.0,
            "technical_stop_loss": 100.0,
            "bid": 119.5,
            "ask": 120.5,
            "volume": 50000,
            "open_interest": 150000,
            "data_source_label": "UPSTOX_V2_REST",
            "exchange_timestamp": None,
        },
    )
    assert bad_no_ts.status_code == 422
    assert "MISSING_EXCHANGE_TIMESTAMP" in bad_no_ts.json()["detail"]["rejection_reasons"]

    # 2. Full verified live-data -> paper entry -> trailing ratchet -> trailing exit lifecycle!
    from backend.app.engines.upstox_market_data import parse_upstox_option_chain_response

    now = datetime(2026, 12, 23, 5, 0, 0, tzinfo=timezone.utc)
    oc = parse_upstox_option_chain_response(
        "NIFTY",
        {
            "data": [
                {
                    "strike_price": 24000,
                    "expiry": "2026-12-31",
                    "underlying_spot_price": 24005.0,
                    "call_options": {
                        "instrument_key": "NSE_FO|99999",
                        "market_data": {"ltp": 120.0, "bid_price": 119.5, "ask_price": 120.5, "volume": 55000, "oi": 220000, "prev_oi": 200000},
                        "option_greeks": {"iv": 13.8, "delta": 0.51, "gamma": 0.0012, "theta": -11.4, "vega": 8.2},
                    },
                    "put_options": {
                        "instrument_key": "NSE_FO|99998",
                        "market_data": {"ltp": 112.0, "bid_price": 111.5, "ask_price": 112.5, "volume": 48000, "oi": 240000, "prev_oi": 210000},
                        "option_greeks": {"iv": 14.1, "delta": -0.49, "gamma": 0.0012, "theta": -11.0, "vega": 8.2},
                    },
                }
            ]
        },
        now_utc=now,
    )
    assert oc["pcr_consistent_expiry"] is True and oc["rows"][0]["ce"]["ltp"] == 120.0
    inst = db_session.query(Instrument).filter(Instrument.symbol == "NIFTY").first()
    inst.lot_size = 75
    db_session.commit()

    leg = oc["rows"][0]["ce"]
    entered = submit_research_entry(
        db_session,
        symbol="NIFTY",
        option_type="CE",
        strike=24000.0,
        expiry_date=oc["expiry_date"],
        entry_price=leg["ltp"],
        technical_stop_loss=105.0,
        bid=leg["bid"],
        ask=leg["ask"],
        volume=leg["volume"],
        open_interest=leg["oi"],
        strategy_code="ORB",
        exit_method="HYBRID_TRAILING",
        data_source_label=oc["data_provider"],
        exchange_timestamp=now,
        signal_bar_ts=int(now.timestamp()),
        now_utc=now,
    )
    assert entered["accepted"] is True

    # Price rallies 120 -> 145 -> 165 (trailing stop ratchets UP, never widens!)
    t1 = tick_research_position(db_session, entered["position_id"], 145.0, now_utc=now)
    t2 = tick_research_position(db_session, entered["position_id"], 165.0, now_utc=now)
    assert t2["trailing_stop"] >= t1["trailing_stop"] > 105.0

    # Pullback below trailed stop exits cleanly & books net profit after charges!
    ex = tick_research_position(db_session, entered["position_id"], t2["trailing_stop"] - 1.0, now_utc=now)
    assert ex["action"] == "CLOSED"
    assert ex["gross_pnl"] > 0 and ex["charges"] > 0 and ex["balance_after"] > 25000.0
