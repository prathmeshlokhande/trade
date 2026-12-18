"""Deterministic NSE/BSE Index Options Buying Transaction Cost Engine.

NOTE: Statutory rates are configurable reference defaults. Verify current broker,
Finance Act (STT), exchange, SEBI, stamp duty, and GST schedules before live trading.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class ChargeSchedule:
    brokerage_per_order: float = 20.0
    stt_sell_pct: float = 0.001  # 0.1% on sell premium value (reference)
    exchange_txn_nse_pct: float = 0.0003503  # 0.03503% (reference)
    exchange_txn_bse_pct: float = 0.000325  # 0.0325% (reference)
    sebi_turnover_pct: float = 0.000001  # INR 10 per crore
    stamp_duty_buy_pct: float = 0.00003  # 0.003% on buy side
    gst_pct: float = 0.18
    slippage_points_per_leg: float = 0.25  # Conservative reference slippage per option point


def calculate_option_round_trip_charges(
    entry_price: float,
    exit_price: float,
    quantity: int,
    exchange: str = "NSE",
    half_spread_points: float = 0.25,
    schedule: ChargeSchedule | None = None,
    prices_include_spread_slippage: bool = False,
) -> dict[str, float]:
    """Compute itemized NSE/BSE index option buying charges.

    Set `prices_include_spread_slippage=True` when entry/exit are executable bid/ask
    fill prices so spread & slippage are NOT double-counted.
    """
    if quantity <= 0 or entry_price <= 0 or exit_price < 0:
        raise ValueError("Invalid entry/exit price or quantity for charge calculation.")

    cfg = schedule or ChargeSchedule()
    buy_value = entry_price * quantity
    sell_value = exit_price * quantity
    total_turnover = buy_value + sell_value

    brokerage = cfg.brokerage_per_order * 2.0
    stt = sell_value * cfg.stt_sell_pct
    exch_rate = cfg.exchange_txn_bse_pct if exchange.upper() == "BSE" else cfg.exchange_txn_nse_pct
    exchange_txn = total_turnover * exch_rate
    sebi_fee = total_turnover * cfg.sebi_turnover_pct
    stamp_duty = buy_value * cfg.stamp_duty_buy_pct
    gst = (brokerage + exchange_txn + sebi_fee) * cfg.gst_pct

    statutory_and_brokerage = brokerage + stt + exchange_txn + sebi_fee + stamp_duty + gst
    if prices_include_spread_slippage:
        spread_cost = 0.0
        slippage_cost = 0.0
    else:
        spread_cost = (half_spread_points * 2.0) * quantity
        slippage_cost = (cfg.slippage_points_per_leg * 2.0) * quantity
    total_all_in = statutory_and_brokerage + spread_cost + slippage_cost

    return {
        "brokerage": round(brokerage, 2),
        "stt": round(stt, 2),
        "exchange_txn": round(exchange_txn, 2),
        "sebi_fee": round(sebi_fee, 2),
        "stamp_duty": round(stamp_duty, 2),
        "gst": round(gst, 2),
        "statutory_and_brokerage": round(statutory_and_brokerage, 2),
        "spread_cost": round(spread_cost, 2),
        "slippage_cost": round(slippage_cost, 2),
        "total_all_in_cost": round(total_all_in, 2),
        "breakeven_points": round(total_all_in / quantity, 2),
    }
