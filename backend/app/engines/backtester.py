"""M5: Event-driven Historical Option Backtesting Engine (zero look-ahead, conservative SL/TP).

Policy:
- Never derives synthetic option premiums from index prices and labels them actual traded data.
- When both SL and Target fall inside the same bar and intrabar order is unknown, uses
  conservative SL-first assumption AND increments `ambiguous_candles`.
"""

import math
import random
from typing import Any
import numpy as np
import pandas as pd

from backend.app.engines.charges import ChargeSchedule, calculate_option_round_trip_charges


def run_option_bar_backtest(
    *,
    bars: list[dict[str, Any]],
    entry_indices: list[int],
    lot_size: int,
    initial_capital: float = 25000.0,
    max_risk_inr: float = 250.0,
    stop_loss_pct: float = 0.08,
    target_pct: float = 0.22,
    exchange: str = "NSE",
    data_verification_status: str = "SIMULATED_FIXTURE",
    half_spread_points: float = 0.25,
    schedule: ChargeSchedule | None = None,
    execution_delay_bars: int = 1,
    sl_gap_slippage_points: float = 0.0,
    holidays: set[str] | None = None,
) -> dict[str, Any]:
    if not bars or lot_size <= 0:
        return {"trades": [], "summary": {"total_trades": 0, "verification_status": data_verification_status}, "ambiguous_candles": 0}

    holiday_set = holidays or set()
    capital = initial_capital
    peak_capital = initial_capital
    max_drawdown_pct = 0.0
    trades: list[dict[str, Any]] = []
    ambiguous = 0
    entry_set = set(entry_indices)
    in_pos = False
    pos: dict[str, Any] = {}
    equity_curve: list[dict[str, Any]] = []

    for i, bar in enumerate(bars):
        bar_date = str(bar.get("date", ""))
        if bar_date in holiday_set:
            continue
        o, h, l, c = float(bar["open"]), float(bar["high"]), float(bar["low"]), float(bar["close"])

        if in_pos:
            sl, tp = pos["sl"], pos["tp"]
            hit_sl = l <= sl
            hit_tp = h >= tp
            exit_price = None
            exit_reason = ""
            if hit_sl and hit_tp:
                ambiguous += 1
                # Conservative assumption: SL triggered first when sequence is unknown.
                exit_price = max(0.05, min(o, sl) - sl_gap_slippage_points)
                exit_reason = "AMBIGUOUS_SL_FIRST"
            elif hit_sl:
                exit_price = max(0.05, min(o, sl) - sl_gap_slippage_points)
                exit_reason = "STOP_LOSS"
            elif hit_tp:
                exit_price = tp
                exit_reason = "TARGET_HIT"
            elif bar.get("is_eod"):
                exit_price = c
                exit_reason = "EOD_SQUAREOFF"

            if exit_price is not None:
                charges = calculate_option_round_trip_charges(
                    pos["entry_price"], exit_price, lot_size, exchange, half_spread_points, schedule
                )
                gross = round((exit_price - pos["entry_price"]) * lot_size, 2)
                net = round(gross - charges["total_all_in_cost"], 2)
                capital = round(capital + net, 2)
                peak_capital = max(peak_capital, capital)
                dd = ((peak_capital - capital) / peak_capital * 100.0) if peak_capital > 0 else 0.0
                max_drawdown_pct = max(max_drawdown_pct, dd)
                trades.append(
                    {
                        "entry_idx": pos["entry_idx"],
                        "exit_idx": i,
                        "entry_price": pos["entry_price"],
                        "exit_price": round(exit_price, 2),
                        "quantity": lot_size,
                        "gross_pnl": gross,
                        "total_charges": charges["total_all_in_cost"],
                        "net_pnl": net,
                        "exit_reason": exit_reason,
                        "holding_bars": i - pos["entry_idx"],
                    }
                )
                equity_curve.append({"bar": i, "equity": capital})
                in_pos = False
                pos = {}
        elif (i - execution_delay_bars) in entry_set and o > 0:
            sl = round(o * (1.0 - stop_loss_pct), 2)
            tp = round(o * (1.0 + target_pct), 2)
            est_charges = calculate_option_round_trip_charges(o, sl, lot_size, exchange, half_spread_points, schedule)
            planned_loss = (o - sl) * lot_size + est_charges["total_all_in_cost"]
            # Strictly enforce risk budget without narrowing SL.
            if o * lot_size <= capital and planned_loss <= max_risk_inr:
                in_pos = True
                pos = {"entry_idx": i, "entry_price": o, "sl": sl, "tp": tp}

    net_pnls = [t["net_pnl"] for t in trades]
    wins = [p for p in net_pnls if p > 0]
    losses = [p for p in net_pnls if p < 0]
    win_sum = sum(wins)
    loss_sum = abs(sum(losses))

    summary = {
        "total_trades": len(trades),
        "winning_trades": len(wins),
        "losing_trades": len(losses),
        "win_rate_pct": round((len(wins) / len(trades)) * 100.0, 2) if trades else None,
        "net_pnl": round(sum(net_pnls), 2),
        "final_capital": capital,
        "roi_pct": round(((capital - initial_capital) / initial_capital) * 100.0, 2),
        "total_charges": round(sum(t["total_charges"] for t in trades), 2),
        "profit_factor": round(win_sum / loss_sum, 2) if loss_sum > 0 else None,
        "expectancy_per_trade": round(sum(net_pnls) / len(trades), 2) if trades else None,
        "max_drawdown_pct": round(max_drawdown_pct, 2),
        "ambiguous_candles": ambiguous,
        "verification_status": data_verification_status,
    }
    return {"trades": trades, "equity_curve": equity_curve, "summary": summary, "ambiguous_candles": ambiguous}


def walk_forward_split(total_bars: int, n_folds: int = 3, train_ratio: float = 0.7) -> list[dict[str, tuple[int, int]]]:
    """Chronological walk-forward slices guaranteeing train_end <= test_start."""
    if total_bars < n_folds * 10 or not (0.3 < train_ratio < 0.9):
        return []
    fold_size = total_bars // n_folds
    slices = []
    for k in range(n_folds):
        start = k * fold_size
        end = start + fold_size if k < n_folds - 1 else total_bars
        split = start + int((end - start) * train_ratio)
        slices.append({"train": (start, split), "test": (split, end)})
    return slices


def monte_carlo_drawdown_simulation(net_pnls: list[float], initial_capital: float = 25000.0, iterations: int = 500, seed: int = 42) -> dict[str, Any]:
    if not net_pnls:
        return {"iterations": 0, "p50_final_capital": initial_capital, "p95_max_drawdown_pct": 0.0, "risk_of_ruin_pct": 0.0}
    rng = random.Random(seed)
    finals = []
    dds = []
    ruin_count = 0
    for _ in range(iterations):
        sample = list(net_pnls)
        rng.shuffle(sample)
        eq = initial_capital
        peak = initial_capital
        max_dd = 0.0
        for p in sample:
            eq += p
            peak = max(peak, eq)
            if peak > 0:
                max_dd = max(max_dd, (peak - eq) / peak * 100.0)
            if eq <= initial_capital * 0.5:
                ruin_count += 1
                break
        finals.append(eq)
        dds.append(max_dd)

    finals.sort()
    dds.sort()
    return {
        "iterations": iterations,
        "p05_final_capital": round(finals[int(0.05 * (iterations - 1))], 2),
        "p50_final_capital": round(finals[int(0.50 * (iterations - 1))], 2),
        "p95_final_capital": round(finals[int(0.95 * (iterations - 1))], 2),
        "p95_max_drawdown_pct": round(dds[int(0.95 * (iterations - 1))], 2),
        "risk_of_ruin_pct": round((ruin_count / iterations) * 100.0, 2),
    }


def detect_overfitting(in_sample_expectancy: float, out_of_sample_expectancy: float) -> dict[str, Any]:
    if in_sample_expectancy <= 0:
        return {"overfit_flag": True, "degradation_pct": 100.0, "reason": "Non-positive in-sample expectancy."}
    degradation = ((in_sample_expectancy - out_of_sample_expectancy) / abs(in_sample_expectancy)) * 100.0
    overfit = out_of_sample_expectancy <= 0 or degradation > 50.0
    return {
        "overfit_flag": overfit,
        "degradation_pct": round(degradation, 2),
        "reason": "Severe IS→OOS degradation detected." if overfit else "Stable IS→OOS expectancy ratio.",
    }


def strategy_correlation_matrix(return_series: dict[str, list[float]]) -> dict[str, dict[str, float]]:
    if not return_series:
        return {}
    df = pd.DataFrame({k: pd.Series(v, dtype="float64") for k, v in return_series.items()}).fillna(0.0)
    corr = df.corr().fillna(0.0)
    return {row: {col: round(float(corr.loc[row, col]), 3) for col in corr.columns} for row in corr.index}


def compare_champion_vs_challenger(champion: dict[str, Any], challenger: dict[str, Any], min_trades: int = 30) -> dict[str, Any]:
    ch_n, cl_n = int(champion.get("total_trades", 0)), int(challenger.get("total_trades", 0))
    if cl_n < min_trades:
        return {"promote_recommended": False, "auto_deploy": False, "reason": f"Challenger has insufficient sample ({cl_n} < {min_trades})."}
    ch_exp = float(champion.get("expectancy_per_trade") or 0.0)
    cl_exp = float(challenger.get("expectancy_per_trade") or 0.0)
    ch_dd = float(champion.get("max_drawdown_pct") or 100.0)
    cl_dd = float(challenger.get("max_drawdown_pct") or 100.0)
    better = cl_exp > ch_exp and cl_dd <= ch_dd * 1.15
    return {
        "promote_recommended": better,
        "auto_deploy": False,  # NEVER auto-deploy into live trading.
        "reason": "Challenger improved expectancy within drawdown tolerance (manual approval required)."
        if better
        else "Retain champion configuration.",
        "deltas": {
            "expectancy_diff": round(cl_exp - ch_exp, 2),
            "drawdown_diff_pct": round(cl_dd - ch_dd, 2),
            "champion_trades": ch_n,
            "challenger_trades": cl_n,
        },
    }
