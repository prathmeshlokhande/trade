"""Signal Validation Engine: strict protection against fake, stale, missing, expired & over-budget setups."""

from datetime import date, datetime, timezone
from typing import Any
from backend.app.engines.market_calendar import KOLKATA_TZ, is_market_open_ist, validate_expiry_date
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
    bid: float | None,
    ask: float | None,
    volume: int | None,
    open_interest: int | None,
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
    # Strict verified-data guards (optional defaults preserve backward compatibility for unit tests)
    expiry_date: str | None = None,
    exchange_timestamp: datetime | None = None,
    data_age_seconds: float | None = None,
    max_staleness_seconds: float = 15.0,
    lot_size_verified: bool | None = None,
    data_conflict: bool = False,
    require_verified_live: bool = False,
    now_utc: datetime | None = None,
    check_market_hours: bool = False,
) -> dict[str, Any]:
    reasons: list[str] = []
    now = now_utc or datetime.now(timezone.utc)
    src_upper = (data_source or "").upper()

    if kill_switch_active:
        reasons.append("KILL_SWITCH_ACTIVE")

    if data_conflict or src_upper == "DATA_CONFLICT":
        reasons.append("DATA_CONFLICT")

    # Never allow simulated / proxy option premiums in LIVE or strict verified-live mode.
    if mode.upper() == "LIVE" and (not is_live_data or src_upper in ("SIMULATED", "SIMULATED_OPTION_PROXY", "CSV_REPLAY", "DATA UNAVAILABLE", "DISCONNECTED", "STALE", "DELAYED")):
        reasons.append("SIMULATED_DATA_FORBIDDEN_IN_LIVE")

    if require_verified_live:
        if src_upper in ("SIMULATED", "SIMULATED_OPTION_PROXY"):
            reasons.append("SIMULATED_OPTION_PREMIUM_FORBIDDEN")
        if not is_live_data or src_upper not in ("VERIFIED LIVE", "UPSTOX_V3_WS", "UPSTOX_V2_REST"):
            reasons.append("DATA_NOT_VERIFIED_LIVE")
        if exchange_timestamp is None:
            reasons.append("MISSING_EXCHANGE_TIMESTAMP")
        if data_age_seconds is not None and data_age_seconds > max_staleness_seconds:
            reasons.append("STALE_DATA")
        elif exchange_timestamp is not None:
            ex_dt = exchange_timestamp if exchange_timestamp.tzinfo else exchange_timestamp.replace(tzinfo=timezone.utc)
            if (now - ex_dt).total_seconds() > max_staleness_seconds:
                reasons.append("STALE_DATA")

    if check_market_hours and not is_market_open_ist(now):
        reasons.append("MARKET_CLOSED_OR_HOLIDAY")

    if expiry_date:
        exp_chk = validate_expiry_date(expiry_date, as_of=now.astimezone(KOLKATA_TZ).date())
        if not exp_chk["valid"]:
            reasons.append(exp_chk["reason"])

    if lot_size <= 0:
        reasons.append("INVALID_LOT_SIZE")
    elif lot_size_verified is False:
        reasons.append("UNVERIFIED_LOT_SIZE")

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

    if open_interest is None:
        reasons.append("MISSING_OPEN_INTEREST")
    elif volume is None or volume < min_volume or open_interest < min_oi:
        reasons.append("ILLIQUID_OPTION_CONTRACT")

    if bid is None or ask is None:
        reasons.append("MISSING_BID_ASK")
        half_spread = 0.25
    elif entry_price <= 0 or bid <= 0 or ask < bid:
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
        lot_size=max(1, lot_size),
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
