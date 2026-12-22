"""Dynamic Profit-Maximization Exit Engine (5 configurable exit strategies).

Invariants:
- No mandatory fixed profit cap: profitable trades run freely beyond fixed targets.
- Trailing stops move ONLY in the favorable direction (monotonically non-decreasing for long CE/PE).
- Initial technical stop is NEVER artificially narrowed.
- Accounts for brokerage, statutory charges, spread and slippage via `charges.py`.
- Mandatory intraday EOD square-off at 15:15 IST.
"""

from typing import Any
from backend.app.engines.charges import calculate_option_round_trip_charges

EXIT_METHODS = (
    "ATR_TRAILING",
    "STRUCTURE_TRAILING",
    "BREAKEVEN_DYNAMIC",
    "TREND_REVERSAL",
    "HYBRID_TRAILING",
)


def compute_next_trailing_stop(
    *,
    method: str,
    entry_price: float,
    initial_stop: float,
    current_stop: float,
    current_price: float,
    peak_price: float,
    atr_option: float,
    swing_low: float | None = None,
    breakeven_cushion_pts: float = 0.0,
) -> float:
    """Compute updated stop loss guaranteed to NEVER move against the position."""
    m = method.upper()
    initial_risk = max(0.05, entry_price - initial_stop)
    safe_atr = max(0.5, atr_option)
    candidate = current_stop

    if m == "ATR_TRAILING":
        # Wide dynamic trail (2.0 * option ATR) so winners run past fixed targets.
        candidate = peak_price - (2.0 * safe_atr)
    elif m == "STRUCTURE_TRAILING":
        if swing_low is not None and swing_low > 0:
            candidate = swing_low
        else:
            candidate = peak_price - (1.8 * safe_atr)
    elif m == "BREAKEVEN_DYNAMIC":
        if peak_price >= entry_price + initial_risk:
            be_stop = entry_price + breakeven_cushion_pts
            trail = peak_price - (1.5 * safe_atr)
            candidate = max(be_stop, trail)
    elif m == "TREND_REVERSAL":
        # Relies primarily on trend reversal signal; preserves initial SL as floor.
        candidate = current_stop
    elif m == "HYBRID_TRAILING":
        gain = peak_price - entry_price
        if gain >= 2.0 * initial_risk:
            # Protect accumulated profits tightly once trend extends > +2R.
            atr_tight = peak_price - (1.25 * safe_atr)
            struct = swing_low if (swing_low is not None and swing_low > 0) else atr_tight
            candidate = max(entry_price + breakeven_cushion_pts, atr_tight, struct)
        elif gain >= initial_risk:
            candidate = max(entry_price + breakeven_cushion_pts, peak_price - (1.75 * safe_atr))

    # Strict monotonic invariant: trailing stop NEVER loosens below current_stop or initial_stop.
    return round(max(initial_stop, current_stop, candidate), 2)


def evaluate_dynamic_exit(
    *,
    method: str,
    entry_price: float,
    initial_stop: float,
    current_stop: float,
    current_price: float,
    peak_price: float,
    atr_option: float,
    swing_low: float | None = None,
    trend_reversed: bool = False,
    is_eod: bool = False,
    breakeven_cushion_pts: float = 0.0,
) -> dict[str, Any]:
    """Evaluate one bar/tick for a long CE/PE position under a chosen dynamic exit method."""
    if is_eod:
        return {"action": "EXIT", "exit_price": round(current_price, 2), "exit_reason": "EOD_SQUAREOFF", "new_stop": current_stop}

    new_stop = compute_next_trailing_stop(
        method=method,
        entry_price=entry_price,
        initial_stop=initial_stop,
        current_stop=current_stop,
        current_price=current_price,
        peak_price=peak_price,
        atr_option=atr_option,
        swing_low=swing_low,
        breakeven_cushion_pts=breakeven_cushion_pts,
    )

    # Initial technical stop or trailing stop check.
    if current_price <= new_stop:
        reason = "TRAILING_STOP" if new_stop > initial_stop else "TECHNICAL_STOP_LOSS"
        return {"action": "EXIT", "exit_price": round(new_stop, 2), "exit_reason": reason, "new_stop": new_stop}

    if trend_reversed and method.upper() in ("TREND_REVERSAL", "HYBRID_TRAILING"):
        # Only exit on reversal in HYBRID once trade is near/past break-even or clearly reversing.
        if method.upper() == "TREND_REVERSAL" or current_price >= entry_price + breakeven_cushion_pts:
            return {"action": "EXIT", "exit_price": round(current_price, 2), "exit_reason": "TREND_REVERSAL_EXIT", "new_stop": new_stop}

    return {
        "action": "TRAILING_UPDATED" if new_stop > current_stop else "HOLD",
        "exit_price": None,
        "exit_reason": "",
        "new_stop": new_stop,
    }


def compare_dynamic_exit_methods(
    *,
    entry_paths: list[dict[str, Any]],
    initial_capital: float = 25000.0,
    exchange: str = "NSE",
    oos_split_ratio: float = 0.7,
) -> list[dict[str, Any]]:
    """Run all 5 dynamic exit strategies against IDENTICAL entry signals on independent ledgers.

    Ranks by out-of-sample (chronological tail) NET PROFIT after all costs, reporting
    drawdown and profit factor alongside full-sample metrics.
    """
    rankings: list[dict[str, Any]] = []
    split_idx = max(1, int(len(entry_paths) * oos_split_ratio)) if len(entry_paths) >= 2 else 0

    for method in EXIT_METHODS:
        eq = initial_capital
        peak_eq = initial_capital
        max_dd_pct = 0.0
        net_pnls: list[float] = []
        oos_net_pnls: list[float] = []
        total_charges = 0.0

        for idx, path in enumerate(entry_paths):
            prices: list[float] = path["prices"]
            if len(prices) < 2:
                continue
            entry_p = float(prices[0])
            init_sl = float(path["initial_stop"])
            qty = int(path["quantity"])
            atr_opt = float(path.get("atr_option", max(1.0, (entry_p - init_sl) * 0.5)))
            reversals = set(path.get("reversal_bars", []))

            cur_sl = init_sl
            peak_p = entry_p
            exit_p = float(prices[-1])
            charges_be = calculate_option_round_trip_charges(entry_p, entry_p, qty, exchange=exchange)
            be_pts = charges_be["breakeven_points"]

            for b in range(1, len(prices)):
                p = float(prices[b])
                peak_p = max(peak_p, p)
                sw_low = min(float(x) for x in prices[max(0, b - 2) : b + 1]) if b >= 2 else None
                res = evaluate_dynamic_exit(
                    method=method,
                    entry_price=entry_p,
                    initial_stop=init_sl,
                    current_stop=cur_sl,
                    current_price=p,
                    peak_price=peak_p,
                    atr_option=atr_opt,
                    swing_low=sw_low,
                    trend_reversed=(b in reversals),
                    is_eod=(b == len(prices) - 1),
                    breakeven_cushion_pts=be_pts,
                )
                cur_sl = res["new_stop"]
                if res["action"] == "EXIT":
                    exit_p = float(res["exit_price"])
                    break

            chg = calculate_option_round_trip_charges(entry_p, exit_p, qty, exchange=exchange)
            gross = (exit_p - entry_p) * qty
            net = round(gross - chg["total_all_in_cost"], 2)
            total_charges += chg["total_all_in_cost"]
            net_pnls.append(net)
            if idx >= split_idx:
                oos_net_pnls.append(net)
            eq += net
            peak_eq = max(peak_eq, eq)
            if peak_eq > 0:
                max_dd_pct = max(max_dd_pct, (peak_eq - eq) / peak_eq * 100.0)

        wins = [p for p in net_pnls if p > 0]
        losses = [p for p in net_pnls if p < 0]
        loss_sum = abs(sum(losses))
        rankings.append(
            {
                "exit_method": method,
                "trades": len(net_pnls),
                "net_profit": round(sum(net_pnls), 2),
                "oos_net_profit": round(sum(oos_net_pnls), 2),
                "total_charges": round(total_charges, 2),
                "max_drawdown_pct": round(max_dd_pct, 2),
                "profit_factor": round(sum(wins) / loss_sum, 2) if loss_sum > 0 else None,
                "win_rate_pct": round((len(wins) / len(net_pnls)) * 100.0, 2) if net_pnls else None,
            }
        )

    rankings.sort(key=lambda r: (r["oos_net_profit"], r["net_profit"]), reverse=True)
    return rankings
