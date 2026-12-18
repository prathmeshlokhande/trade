"""Signal Validation Engine: rejects weak, stale, simulated (live), illiquid, or over-budget setups."""

from typing import Any
from backend.app.engines.position_sizing import size_option_buy_position


def validate_trade_setup(
    *,
    mode: str,
    data_source: str,
    is_live_data: bool,
    kill_switch_active: bool,
    option_type: str,
    entry_price: float,
    stop_loss_price: float,
    target_price: float,
    bid: float,
    ask: float,
    volume: int,
    open_interest: int,
    lot_size: int,
    available_capital: float,
    max_risk_inr: float,
    min_net_rr: float,
    daily_loss_so_far: float,
    max_daily_loss_inr: float,
    trades_today: int,
    max_trades_per_day: int,
    open_positions_count: int,
    max_simultaneous_positions: int,
    exchange: str = "NSE",
    signal_score: float = 0.0,
    min_signal_score: float = 0.6,
    conflicting_signals: bool = False,
    min_volume: int = 1000,
    min_oi: int = 5000,
    max_spread_pct: float = 3.5,
) -> dict[str, Any]:
    reasons: list[str] = []

    if kill_switch_active:
        reasons.append("KILL_SWITCH_ACTIVE")

    if mode.upper() == "LIVE" and (not is_live_data or data_source in ("SIMULATED", "CSV_REPLAY")):
        reasons.append("SIMULATED_DATA_FORBIDDEN_IN_LIVE")

    if option_type.upper() not in ("CE", "PE"):
        reasons.append("OPTIONS_BUYING_CE_PE_ONLY")

    if open_positions_count >= max_simultaneous_positions:
        reasons.append("MAX_SIMULTANEOUS_POSITIONS")

    if trades_today >= max_trades_per_day:
        reasons.append("MAX_TRADES_PER_DAY")

    if daily_loss_so_far >= max_daily_loss_inr:
        reasons.append("DAILY_LOSS_LIMIT_REACHED")

    if conflicting_signals:
        reasons.append("CONFLICTING_SIGNALS")

    if signal_score < min_signal_score:
        reasons.append("WEAK_SIGNAL_SCORE")

    if volume < min_volume or open_interest < min_oi:
        reasons.append("ILLIQUID_OPTION_CONTRACT")

    if entry_price <= 0 or bid <= 0 or ask < bid:
        reasons.append("INVALID_OPTION_QUOTE")
        half_spread = 0.25
    else:
        spread_pct = ((ask - bid) / entry_price) * 100.0
        half_spread = (ask - bid) / 2.0
        if spread_pct > max_spread_pct:
            reasons.append("WIDE_BID_ASK_SPREAD")

    sizing = size_option_buy_position(
        entry_price=entry_price,
        stop_loss_price=stop_loss_price,
        target_price=target_price,
        lot_size=lot_size,
        available_capital=available_capital,
        max_risk_inr=max_risk_inr,
        exchange=exchange,
        half_spread_points=half_spread,
    )

    if sizing["decision"] != "APPROVED":
        reasons.append("RISK_BUDGET_OR_CAPITAL_EXCEEDED")
    elif sizing.get("net_risk_reward_ratio", 0.0) < min_net_rr:
        reasons.append("INSUFFICIENT_NET_RISK_REWARD")

    return {
        "approved": len(reasons) == 0,
        "decision": "APPROVED" if len(reasons) == 0 else "NO TRADE",
        "rejection_reasons": reasons,
        "sizing": sizing,
        "score_disclaimer": "Signal score is uncalibrated and is NOT a probability of profit.",
    }
