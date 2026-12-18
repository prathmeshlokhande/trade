"""Capital Protection, Drawdown-Based Scaling & Compounding Simulation Engine."""


def compute_drawdown_risk_factor(
    current_capital: float,
    peak_capital: float,
    reduce_at_dd_pct: float = 5.0,
    suspend_at_dd_pct: float = 10.0,
) -> dict:
    if peak_capital <= 0:
        return {"drawdown_pct": 0.0, "risk_multiplier": 0.0, "status": "SUSPENDED"}
    dd_pct = max(0.0, ((peak_capital - current_capital) / peak_capital) * 100.0)
    if dd_pct >= suspend_at_dd_pct:
        return {"drawdown_pct": round(dd_pct, 2), "risk_multiplier": 0.0, "status": "SUSPENDED"}
    if dd_pct >= reduce_at_dd_pct:
        return {"drawdown_pct": round(dd_pct, 2), "risk_multiplier": 0.5, "status": "REDUCED_RISK"}
    # Never auto-increase risk multiplier above 1.0 solely due to wins.
    return {"drawdown_pct": round(dd_pct, 2), "risk_multiplier": 1.0, "status": "NORMAL"}


def simulate_capital_growth(
    trade_net_pnls: list[float],
    starting_capital: float = 25000.0,
    reinvest_profits: bool = False,
    base_max_risk_inr: float = 250.0,
) -> dict:
    capital = starting_capital
    peak = starting_capital
    curve = [{"trade": 0, "capital": capital, "drawdown_pct": 0.0}]
    for idx, pnl in enumerate(trade_net_pnls, start=1):
        capital = round(capital + pnl, 2)
        peak = max(peak, capital)
        dd = round(((peak - capital) / peak) * 100.0, 2) if peak > 0 else 0.0
        curve.append({"trade": idx, "capital": capital, "drawdown_pct": dd})

    # Reinvestment note: live risk increases STILL require explicit human approval.
    effective_risk_budget = base_max_risk_inr if not reinvest_profits else min(base_max_risk_inr * 1.0, round(capital * 0.01, 2))
    return {
        "starting_capital": starting_capital,
        "ending_capital": capital,
        "max_drawdown_pct": max(p["drawdown_pct"] for p in curve),
        "reinvest_profits": reinvest_profits,
        "recommended_risk_budget_inr": effective_risk_budget,
        "auto_scale_live_risk": False,
        "curve": curve,
    }
