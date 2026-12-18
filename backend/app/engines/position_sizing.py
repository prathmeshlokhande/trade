"""Dynamic Position Sizing Engine (lot-aligned, never narrows a valid stop loss)."""

from typing import Any
from backend.app.engines.charges import ChargeSchedule, calculate_option_round_trip_charges


def size_option_buy_position(
    entry_price: float,
    stop_loss_price: float,
    target_price: float,
    lot_size: int,
    available_capital: float,
    max_risk_inr: float = 250.0,
    exchange: str = "NSE",
    half_spread_points: float = 0.25,
    schedule: ChargeSchedule | None = None,
    lot_size_verified: bool = True,
    require_verified_lot_size: bool = False,
) -> dict[str, Any]:
    """Compute maximum safe whole lots under capital & INR risk limits.

    Invariant: If 1 minimum lot exceeds max_risk_inr or available_capital, return NO TRADE.
    """
    if require_verified_lot_size and not lot_size_verified:
        return {"decision": "NO TRADE", "lots": 0, "quantity": 0, "reason": "Instrument lot size is unverified against exchange/broker master."}
    if lot_size <= 0:
        return {"decision": "NO TRADE", "lots": 0, "quantity": 0, "reason": "Invalid exchange lot size."}
    if entry_price <= 0 or stop_loss_price <= 0:
        return {"decision": "NO TRADE", "lots": 0, "quantity": 0, "reason": "Invalid option premium or stop loss."}
    if stop_loss_price >= entry_price:
        return {"decision": "NO TRADE", "lots": 0, "quantity": 0, "reason": "Long option stop loss must be below entry price."}
    if target_price <= entry_price:
        return {"decision": "NO TRADE", "lots": 0, "quantity": 0, "reason": "Target price must be above entry price."}

    # Evaluate exact cost basis for 1 lot at SL and Target.
    sl_charges_1lot = calculate_option_round_trip_charges(
        entry_price=entry_price,
        exit_price=stop_loss_price,
        quantity=lot_size,
        exchange=exchange,
        half_spread_points=half_spread_points,
        schedule=schedule,
    )
    tp_charges_1lot = calculate_option_round_trip_charges(
        entry_price=entry_price,
        exit_price=target_price,
        quantity=lot_size,
        exchange=exchange,
        half_spread_points=half_spread_points,
        schedule=schedule,
    )

    per_lot_capital = round(entry_price * lot_size, 2)
    per_lot_loss = round((entry_price - stop_loss_price) * lot_size + sl_charges_1lot["total_all_in_cost"], 2)
    per_lot_profit = round((target_price - entry_price) * lot_size - tp_charges_1lot["total_all_in_cost"], 2)

    if per_lot_capital > available_capital:
        return {
            "decision": "NO TRADE",
            "lots": 0,
            "quantity": 0,
            "deployed_capital": per_lot_capital,
            "planned_loss_inr": per_lot_loss,
            "reason": f"1 lot premium ({per_lot_capital:.2f}) exceeds available capital ({available_capital:.2f}).",
            "sl_charges_1lot": sl_charges_1lot,
        }

    if per_lot_loss > max_risk_inr:
        return {
            "decision": "NO TRADE",
            "lots": 0,
            "quantity": 0,
            "deployed_capital": per_lot_capital,
            "planned_loss_inr": per_lot_loss,
            "net_reward_inr": per_lot_profit,
            "reason": (
                f"Minimum 1 lot ({lot_size} qty) planned loss INR {per_lot_loss:.2f} "
                f"exceeds max risk INR {max_risk_inr:.2f}. Stop loss NOT narrowed."
            ),
            "sl_charges_1lot": sl_charges_1lot,
        }

    # Note: brokerage is flat per order (not strictly linear per lot), so verify final total safely.
    max_lots_risk = max(1, int(max_risk_inr // per_lot_loss)) if per_lot_loss > 0 else 0
    max_lots_cap = int(available_capital // per_lot_capital) if per_lot_capital > 0 else 0
    lots = max(1, min(max_lots_risk, max_lots_cap))
    while lots > 0:
        qty = lots * lot_size
        sl_charges = calculate_option_round_trip_charges(entry_price, stop_loss_price, qty, exchange, half_spread_points, schedule)
        tp_charges = calculate_option_round_trip_charges(entry_price, target_price, qty, exchange, half_spread_points, schedule)
        planned_loss = round((entry_price - stop_loss_price) * qty + sl_charges["total_all_in_cost"], 2)
        if planned_loss <= max_risk_inr and round(entry_price * qty, 2) <= available_capital:
            break
        lots -= 1

    if lots == 0:
        return {"decision": "NO TRADE", "lots": 0, "quantity": 0, "reason": "No whole-lot size satisfies risk budget after all-in costs."}

    qty = lots * lot_size
    net_reward = round((target_price - entry_price) * qty - tp_charges["total_all_in_cost"], 2)
    net_rr = round(net_reward / planned_loss, 2) if planned_loss > 0 else 0.0

    return {
        "decision": "APPROVED",
        "lots": lots,
        "quantity": qty,
        "deployed_capital": round(entry_price * qty, 2),
        "planned_loss_inr": planned_loss,
        "net_reward_inr": net_reward,
        "net_risk_reward_ratio": net_rr,
        "sl_charges": sl_charges,
        "tp_charges": tp_charges,
        "reason": f"{lots} lot(s) ({qty} qty) fit within INR {max_risk_inr:.2f} risk budget.",
    }
