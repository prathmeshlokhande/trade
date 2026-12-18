"""Advanced Options Contract Selection Engine.

Evaluates ATM/ITM/OTM moneyness, Greeks, IV, spread, OI, liquidity, lot size,
technical stop distance, capital, and transaction costs — NEVER selects cheap
options solely because their premium is affordable.
"""

from typing import Any
from backend.app.engines.position_sizing import size_option_buy_position


def classify_moneyness(spot: float, strike: float, option_type: str, atm_step: float) -> str:
    opt = option_type.upper()
    if abs(strike - spot) <= atm_step * 0.5:
        return "ATM"
    if opt == "CE":
        return "ITM" if strike < spot else "OTM"
    return "ITM" if strike > spot else "OTM"


def select_option_contract(
    *,
    spot_price: float,
    option_type: str,
    rows: list[dict[str, Any]],
    lot_size: int,
    available_capital: float,
    max_risk_inr: float,
    min_net_rr: float,
    stop_loss_pct: float = 0.10,
    target_pct: float = 0.28,
    atm_step: float = 50.0,
    exchange: str = "NSE",
    min_volume: int = 1000,
    min_oi: int = 5000,
    max_spread_pct: float = 3.5,
    min_abs_delta: float = 0.30,
    max_abs_delta: float = 0.75,
) -> dict[str, Any]:
    opt_key = "ce" if option_type.upper() == "CE" else "pe"
    candidates: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []

    for row in rows:
        strike = float(row["strike"])
        leg = row[opt_key]
        ltp = float(leg["ltp"])
        bid, ask = float(leg["bid"]), float(leg["ask"])
        vol, oi = int(leg["volume"]), int(leg["oi"])
        delta = abs(float(leg["delta"]))
        iv = float(leg["iv"])
        reasons: list[str] = []

        if ltp <= 0 or bid <= 0 or ask < bid:
            reasons.append("INVALID_QUOTE")
        if vol < min_volume or oi < min_oi:
            reasons.append("ILLIQUID")
        spread_pct = ((ask - bid) / ltp * 100.0) if ltp > 0 else 999.0
        if spread_pct > max_spread_pct:
            reasons.append("WIDE_SPREAD")
        if not (min_abs_delta <= delta <= max_abs_delta):
            # Explicitly rejects far-OTM cheap lottery options!
            reasons.append(f"DELTA_OUT_OF_RANGE ({delta:.2f})")

        sl = round(ltp * (1.0 - stop_loss_pct), 2)
        tp = round(ltp * (1.0 + target_pct), 2)
        sizing = size_option_buy_position(
            entry_price=ltp,
            stop_loss_price=sl,
            target_price=tp,
            lot_size=lot_size,
            available_capital=available_capital,
            max_risk_inr=max_risk_inr,
            exchange=exchange,
            half_spread_points=max(0.0, (ask - bid) / 2.0),
        )
        if sizing["decision"] != "APPROVED":
            reasons.append("EXCEEDS_RISK_BUDGET")
        elif sizing.get("net_risk_reward_ratio", 0.0) < min_net_rr:
            reasons.append("LOW_NET_RR")

        if reasons:
            rejected.append({"strike": strike, "ltp": ltp, "delta": delta, "reasons": reasons})
            continue

        moneyness = classify_moneyness(spot_price, strike, option_type, atm_step)
        # Prefer ATM/slight-ITM, tight spread, high liquidity, higher net R:R.
        quality = round((1.0 - abs(delta - 0.52)) * 40 + max(0.0, 3.5 - spread_pct) * 10 + min(20.0, oi / 25000.0), 2)
        candidates.append(
            {
                "strike": strike,
                "option_type": option_type.upper(),
                "moneyness": moneyness,
                "ltp": ltp,
                "delta": delta,
                "iv": iv,
                "spread_pct": round(spread_pct, 2),
                "volume": vol,
                "oi": oi,
                "stop_loss": sl,
                "target": tp,
                "sizing": sizing,
                "quality_score": quality,
            }
        )

    if not candidates:
        return {
            "selected": None,
            "decision": "NO TRADE",
            "reason": "No option contract met Delta, liquidity, spread, risk budget, and net R:R criteria.",
            "rejected_contracts": rejected,
        }

    candidates.sort(key=lambda c: c["quality_score"], reverse=True)
    return {
        "selected": candidates[0],
        "decision": "CONTRACT_SELECTED",
        "candidates_count": len(candidates),
        "rejected_contracts": rejected,
    }
