"""M5: Research-Only Parameter Optimization Engine (Grid / Random / Stress Test).

Never deploys optimized parameters automatically into live trading.
"""

from itertools import product
import random
from typing import Any

from backend.app.engines.backtester import run_option_bar_backtest
from backend.app.engines.charges import ChargeSchedule


def grid_search_research(
    bars: list[dict[str, Any]],
    entry_indices: list[int],
    lot_size: int,
    sl_grid: list[float],
    tp_grid: list[float],
    max_risk_inr: float = 250.0,
    exchange: str = "NSE",
) -> dict[str, Any]:
    candidates = []
    for sl_pct, tp_pct in product(sl_grid, tp_grid):
        if tp_pct <= sl_pct * 1.5:
            continue
        res = run_option_bar_backtest(
            bars=bars,
            entry_indices=entry_indices,
            lot_size=lot_size,
            max_risk_inr=max_risk_inr,
            stop_loss_pct=sl_pct,
            target_pct=tp_pct,
            exchange=exchange,
        )
        s = res["summary"]
        exp = s.get("expectancy_per_trade") or -9999.0
        dd = max(0.5, float(s.get("max_drawdown_pct") or 0.5))
        # Prioritize net expectancy per unit of drawdown rather than raw max profit.
        robust_score = round(exp / dd, 3) if s["total_trades"] > 0 else -9999.0
        candidates.append(
            {
                "stop_loss_pct": sl_pct,
                "target_pct": tp_pct,
                "trades": s["total_trades"],
                "expectancy_per_trade": s.get("expectancy_per_trade"),
                "max_drawdown_pct": s["max_drawdown_pct"],
                "net_pnl": s["net_pnl"],
                "robust_score": robust_score,
            }
        )
    candidates.sort(key=lambda c: c["robust_score"], reverse=True)
    return {"auto_deploy": False, "ranking": candidates, "best": candidates[0] if candidates else None}


def random_search_research(
    bars: list[dict[str, Any]],
    entry_indices: list[int],
    lot_size: int,
    iterations: int = 8,
    seed: int = 7,
) -> dict[str, Any]:
    rng = random.Random(seed)
    sl_vals = [round(rng.uniform(0.04, 0.12), 3) for _ in range(iterations)]
    tp_vals = [round(rng.uniform(0.14, 0.35), 3) for _ in range(iterations)]
    return grid_search_research(bars, entry_indices, lot_size, sl_vals[:3], tp_vals[:3])


def cost_stress_test(
    bars: list[dict[str, Any]],
    entry_indices: list[int],
    lot_size: int,
    slippage_multipliers: tuple[float, ...] = (1.0, 2.0, 3.0),
) -> list[dict[str, Any]]:
    rows = []
    for mult in slippage_multipliers:
        sched = ChargeSchedule(slippage_points_per_leg=0.25 * mult)
        res = run_option_bar_backtest(
            bars=bars,
            entry_indices=entry_indices,
            lot_size=lot_size,
            schedule=sched,
        )
        rows.append(
            {
                "slippage_mult": mult,
                "net_pnl": res["summary"]["net_pnl"],
                "total_charges": res["summary"]["total_charges"],
                "expectancy_per_trade": res["summary"]["expectancy_per_trade"],
            }
        )
    return rows
