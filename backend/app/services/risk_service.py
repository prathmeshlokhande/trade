"""Settings helper, risk guard primitives, and live-trading safety gate evaluation."""

import json
from typing import Any
from sqlalchemy.orm import Session

from backend.app.core.config import get_settings
from backend.app.db.models import SystemSetting
from backend.app.engines.release_gates import evaluate_all_release_gates


def get_setting(db: Session, key: str, default: Any = None) -> Any:
    row = db.query(SystemSetting).filter(SystemSetting.key == key).first()
    if not row:
        return default
    try:
        return json.loads(row.value_json)
    except json.JSONDecodeError:
        return row.value_json


def set_setting(db: Session, key: str, value: Any, category: str = "GENERAL", description: str = "") -> SystemSetting:
    row = db.query(SystemSetting).filter(SystemSetting.key == key).first()
    serialized = json.dumps(value)
    if row:
        row.value_json = serialized
        if description:
            row.description = description
    else:
        row = SystemSetting(
            key=key,
            value_json=serialized,
            category=category,
            description=description,
        )
        db.add(row)
    return row


def get_risk_config(db: Session) -> dict[str, Any]:
    settings = get_settings()
    return {
        "initial_capital_inr": float(get_setting(db, "initial_capital_inr", settings.initial_capital_inr)),
        "max_risk_per_trade_inr": float(get_setting(db, "max_risk_per_trade_inr", settings.max_risk_per_trade_inr)),
        "max_daily_loss_inr": float(get_setting(db, "max_daily_loss_inr", settings.max_daily_loss_inr)),
        "max_trades_per_day": int(get_setting(db, "max_trades_per_day", settings.max_trades_per_day)),
        "min_risk_reward_ratio": float(get_setting(db, "min_risk_reward_ratio", settings.min_risk_reward_ratio)),
        "max_simultaneous_positions": int(get_setting(db, "max_simultaneous_positions", settings.max_simultaneous_positions)),
        "intraday_squareoff_time_ist": str(get_setting(db, "intraday_squareoff_time_ist", settings.intraday_squareoff_time_ist)),
        "options_buying_only": bool(get_setting(db, "options_buying_only", True)),
        "kill_switch_active": bool(get_setting(db, "kill_switch_active", False)),
        "kill_switch_reason": str(get_setting(db, "kill_switch_reason", "")),
        "no_overnight_positions": True,
        "no_averaging_down": True,
        "no_martingale": True,
    }


def evaluate_live_readiness(db: Session) -> dict[str, Any]:
    """Single authoritative release gate evaluation (unified 10 gates + runtime checks)."""
    kill_active = bool(get_setting(db, "kill_switch_active", False))
    active_source = str(get_setting(db, "active_data_source", "SIMULATED"))
    return evaluate_all_release_gates(db, kill_switch_active=kill_active, active_data_source=active_source)


def check_lot_fits_risk_budget(
    entry_price: float,
    stop_loss_price: float,
    lot_size: int,
    estimated_charges_and_slippage: float,
    max_risk_inr: float,
) -> dict[str, Any]:
    """Foundational invariant: never shrink SL to force a trade within budget."""
    if stop_loss_price >= entry_price:
        return {"allowed": False, "decision": "NO TRADE", "reason": "Invalid long option stop loss (>= entry price)."}
    if lot_size <= 0:
        return {"allowed": False, "decision": "NO TRADE", "reason": "Invalid exchange lot size."}

    planned_loss_inr = round((entry_price - stop_loss_price) * lot_size + estimated_charges_and_slippage, 2)
    if planned_loss_inr > max_risk_inr:
        return {
            "allowed": False,
            "decision": "NO TRADE",
            "planned_loss_inr": planned_loss_inr,
            "max_risk_inr": max_risk_inr,
            "reason": (
                f"Minimum 1 lot ({lot_size} qty) planned loss INR {planned_loss_inr:.2f} "
                f"exceeds risk budget INR {max_risk_inr:.2f}. Stop loss NOT narrowed."
            ),
        }
    return {
        "allowed": True,
        "decision": "BUDGET_OK",
        "planned_loss_inr": planned_loss_inr,
        "max_risk_inr": max_risk_inr,
        "reason": "1 lot fits within configured risk budget including estimated charges/slippage.",
    }
