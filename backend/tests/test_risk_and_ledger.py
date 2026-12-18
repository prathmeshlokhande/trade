"""Risk management invariants, budget gate, and capital ledger tests."""

from backend.app.services.risk_service import check_lot_fits_risk_budget


def test_lot_exceeding_risk_budget_returns_no_trade_without_shrinking_sl():
    # NIFTY ref lot 75, entry 120, valid SL 114 => INR 450 + INR 55 charges = INR 505 > INR 250 budget
    result = check_lot_fits_risk_budget(
        entry_price=120.0,
        stop_loss_price=114.0,
        lot_size=75,
        estimated_charges_and_slippage=55.0,
        max_risk_inr=250.0,
    )
    assert result["allowed"] is False
    assert result["decision"] == "NO TRADE"
    assert result["planned_loss_inr"] == 505.0


def test_lot_within_risk_budget_passes():
    # Lot 25, entry 100, SL 94 => INR 150 + INR 55 charges = INR 205 <= INR 250
    result = check_lot_fits_risk_budget(
        entry_price=100.0,
        stop_loss_price=94.0,
        lot_size=25,
        estimated_charges_and_slippage=55.0,
        max_risk_inr=250.0,
    )
    assert result["allowed"] is True
    assert result["decision"] == "BUDGET_OK"
    assert result["planned_loss_inr"] == 205.0


def test_invalid_stop_loss_rejected():
    result = check_lot_fits_risk_budget(
        entry_price=100.0,
        stop_loss_price=105.0,
        lot_size=25,
        estimated_charges_and_slippage=50.0,
        max_risk_inr=250.0,
    )
    assert result["allowed"] is False
    assert result["decision"] == "NO TRADE"


def test_risk_config_validation_and_persistence(client):
    bad = client.put(
        "/api/v1/system/risk-config",
        json={
            "max_risk_per_trade_inr": 600,
            "max_daily_loss_inr": 400,
            "max_trades_per_day": 2,
            "min_risk_reward_ratio": 2.0,
            "max_simultaneous_positions": 1,
            "intraday_squareoff_time_ist": "15:15",
        },
    )
    assert bad.status_code == 400

    good = client.put(
        "/api/v1/system/risk-config",
        json={
            "max_risk_per_trade_inr": 200,
            "max_daily_loss_inr": 400,
            "max_trades_per_day": 2,
            "min_risk_reward_ratio": 2.5,
            "max_simultaneous_positions": 1,
            "intraday_squareoff_time_ist": "15:10",
        },
    )
    assert good.status_code == 200
    assert good.json()["max_risk_per_trade_inr"] == 200.0
    assert good.json()["min_risk_reward_ratio"] == 2.5


def test_capital_ledger_deposit_and_overdraft_prevention(client):
    dep = client.post(
        "/api/v1/analytics/capital-ledger/entry",
        json={"entry_type": "DEPOSIT", "amount": 5000, "description": "Virtual test deposit"},
    )
    assert dep.status_code == 200
    assert dep.json()["balance_after"] == 30000.0

    over = client.post(
        "/api/v1/analytics/capital-ledger/entry",
        json={"entry_type": "WITHDRAWAL", "amount": 999999, "description": "Invalid withdrawal"},
    )
    assert over.status_code == 400
