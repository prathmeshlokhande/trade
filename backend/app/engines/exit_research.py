"""M5: Profit Booking & Exit Method Comparative Research Engine."""

from typing import Any
from backend.app.engines.charges import calculate_option_round_trip_charges


def compare_exit_methods(
    price_paths: list[list[float]],
    lot_size: int,
    num_lots: int = 1,
    initial_sl_pct: float = 0.08,
    fixed_tp_pct: float = 0.22,
    trail_pct: float = 0.10,
    max_hold_bars: int = 12,
    exchange: str = "NSE",
) -> dict[str, dict[str, Any]]:
    """Independently compare Fixed R:R, % Trailing, Break-Even, Time Exit, and Partial Booking.

    Partial booking strictly respects whole exchange lots (`num_lots >= 2` required).
    """
    methods = ("FIXED_RR", "PCT_TRAILING", "BREAKEVEN_THEN_TP", "TIME_EXIT", "PARTIAL_50_AT_1R")
    total_qty = lot_size * max(1, num_lots)
    results: dict[str, dict[str, Any]] = {}

    for method in methods:
        net_pnls: list[float] = []
        holds: list[int] = []
        charges_sum = 0.0

        for path in price_paths:
            if len(path) < 2 or path[0] <= 0:
                continue
            entry = float(path[0])
            sl = entry * (1.0 - initial_sl_pct)
            tp = entry * (1.0 + fixed_tp_pct)
            risk_pts = entry - sl
            peak = entry
            qty_left = total_qty
            realized_gross = 0.0
            total_cost = 0.0
            exit_bar = len(path) - 1
            partial_done = False

            for idx in range(1, len(path)):
                p = float(path[idx])
                peak = max(peak, p)
                exit_bar = idx

                if method == "PCT_TRAILING":
                    sl = max(sl, peak * (1.0 - trail_pct))
                elif method in ("BREAKEVEN_THEN_TP", "PARTIAL_50_AT_1R") and p >= entry + risk_pts:
                    sl = max(sl, entry)
                    # Only split WHOLE exchange lots (never fractional lot quantities).
                    if method == "PARTIAL_50_AT_1R" and not partial_done and num_lots >= 2:
                        lots_to_book = num_lots // 2
                        qty_to_book = lots_to_book * lot_size
                        c_part = calculate_option_round_trip_charges(entry, p, qty_to_book, exchange)
                        realized_gross += (p - entry) * qty_to_book
                        total_cost += c_part["total_all_in_cost"]
                        qty_left -= qty_to_book
                        partial_done = True

                hit_exit = False
                exit_p = p
                if p <= sl:
                    hit_exit, exit_p = True, sl
                elif method in ("FIXED_RR", "BREAKEVEN_THEN_TP", "PARTIAL_50_AT_1R") and p >= tp:
                    hit_exit, exit_p = True, tp
                elif method == "TIME_EXIT" and idx >= max_hold_bars:
                    hit_exit, exit_p = True, p
                elif idx == len(path) - 1:
                    hit_exit, exit_p = True, p

                if hit_exit:
                    c_rem = calculate_option_round_trip_charges(entry, exit_p, qty_left, exchange)
                    realized_gross += (exit_p - entry) * qty_left
                    total_cost += c_rem["total_all_in_cost"]
                    break

            net_pnls.append(round(realized_gross - total_cost, 2))
            charges_sum += total_cost
            holds.append(exit_bar)

        n = len(net_pnls)
        results[method] = {
            "trades": n,
            "net_pnl": round(sum(net_pnls), 2),
            "avg_net_pnl": round(sum(net_pnls) / n, 2) if n else 0.0,
            "total_charges": round(charges_sum, 2),
            "avg_holding_bars": round(sum(holds) / n, 2) if n else 0.0,
            "feasible_note": "Infeasible: requires num_lots >= 2 to respect exchange lot size" if (method == "PARTIAL_50_AT_1R" and num_lots < 2) else "Feasible",
        }
    return results
