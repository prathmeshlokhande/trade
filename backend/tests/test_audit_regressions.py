"""Regression tests covering verified UI, ledger isolation, and profit-factor audit fixes."""

from datetime import datetime, timezone

from backend.app.db.models import CapitalLedger, Instrument, Trade


def test_capital_ledger_summary_never_mixes_modes(client, db_session):
    # Insert separate DEMO and PAPER_RESEARCH ledger rows with different balances.
    db_session.add(
        CapitalLedger(
            entry_type="INITIAL",
            amount=99999.0,
            balance_after=99999.0,
            mode="PAPER_RESEARCH",
            reference_id="PRES-TEST-99",
            description="Research isolated ledger",
            verification_status="PAPER_INITIAL",
        )
    )
    db_session.add(
        CapitalLedger(
            entry_type="INITIAL",
            amount=12345.0,
            balance_after=12345.0,
            mode="DEMO",
            reference_id="DEMO-TEST-12",
            description="Demo isolated ledger",
            verification_status="SANDBOX_EXECUTION",
        )
    )
    db_session.commit()

    res = client.get("/api/v1/analytics/capital-ledger").json()
    assert res["summary"]["mode"] == "PAPER"
    assert res["summary"]["current_capital"] == 25000.0  # Must NOT read 12345 or 99999!

    only_pr = client.get("/api/v1/analytics/capital-ledger?mode=PAPER_RESEARCH").json()
    assert all(r["mode"] == "PAPER_RESEARCH" for r in only_pr["items"])

    # Deposit into PAPER must compute from 25000.0 (PAPER), NOT 12345.0 (DEMO)!
    dep = client.post(
        "/api/v1/analytics/capital-ledger/entry",
        json={"entry_type": "DEPOSIT", "amount": 500.0, "description": "Audit test deposit"},
    )
    assert dep.status_code == 200
    assert dep.json()["balance_after"] == 25500.0


def test_performance_includes_upstox_verified_gross_net_pf_and_real_drawdown(client, db_session):
    inst = db_session.query(Instrument).filter(Instrument.symbol == "NIFTY").first()
    now = datetime(2026, 12, 24, 5, 0, tzinfo=timezone.utc)
    # 1 win (gross +1000, charges 120, net +880) + 1 loss (gross -1500, charges 120, net -1620)
    db_session.add(
        Trade(
            instrument_id=inst.id,
            mode="PAPER_RESEARCH",
            strategy_code="EMA50_ENGULFING",
            trading_symbol="NIFTY 2026-12-29 25300 CE",
            option_type="CE",
            strike=25300.0,
            expiry_date="2026-12-29",
            quantity=65,
            entry_price=100.0,
            exit_price=115.38,
            gross_pnl=1000.0,
            total_charges=120.0,
            net_pnl=880.0,
            exit_reason="TRAILING_STOP",
            verification_status="UPSTOX_V2_REST",
            entry_ts=now,
            exit_ts=now,
        )
    )
    db_session.add(
        Trade(
            instrument_id=inst.id,
            mode="PAPER_RESEARCH",
            strategy_code="EMA50_ENGULFING",
            trading_symbol="NIFTY 2026-12-29 25300 PE",
            option_type="PE",
            strike=25300.0,
            expiry_date="2026-12-29",
            quantity=65,
            entry_price=100.0,
            exit_price=76.92,
            gross_pnl=-1500.0,
            total_charges=120.0,
            net_pnl=-1620.0,
            exit_reason="TECHNICAL_STOP_LOSS",
            verification_status="UPSTOX_V2_REST",
            entry_ts=now,
            exit_ts=now,
        )
    )
    db_session.commit()

    # Performance Analytics must include UPSTOX_V2_REST in VERIFIED bucket with real DD & both PFs!
    perf = client.get("/api/v1/analytics/performance").json()["buckets"]["VERIFIED"]
    assert perf["total_trades"] == 2
    assert perf["gross_profit_factor"] == round(1000.0 / 1500.0, 2)  # 0.67
    assert perf["profit_factor"] == round(880.0 / 1620.0, 2)  # 0.54 (net)
    assert perf["max_drawdown_pct"] > 0.0

    # Overview (explicit PAPER mode) must NOT include PAPER_RESEARCH trades!
    ov_paper = client.get("/api/v1/system/overview?mode=PAPER").json()["cards"]
    assert ov_paper["total_trades"] == 0
    assert ov_paper["current_capital"] == 25000.0

    # Overview (default PAPER_RESEARCH mode) includes the 2 PAPER_RESEARCH trades and disables ₹250/₹500/2 limits!
    ov_pr_resp = client.get("/api/v1/system/overview").json()
    assert ov_pr_resp["selected_mode"] == "PAPER_RESEARCH"
    assert ov_pr_resp["cards"]["total_trades"] == 2
    assert ov_pr_resp["risk_config"]["max_risk_per_trade_inr"] is None
    assert ov_pr_resp["risk_config"]["max_daily_loss_inr"] is None
    assert ov_pr_resp["risk_config"]["max_trades_per_day"] is None

    # PAPER_RESEARCH dashboard exposes both gross_profit_factor and net_profit_factor!
    pr = client.get("/api/v1/paper-research/dashboard").json()["metrics"]
    assert pr["gross_profit_factor"] == round(1000.0 / 1500.0, 2)
    assert pr["net_profit_factor"] == round(880.0 / 1620.0, 2)
