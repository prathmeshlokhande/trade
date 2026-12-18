"""Options Analytics Engine: Black-Scholes pricing, Greeks, PCR, Max Pain, and OI walls."""

import math
from typing import Any


def _norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _norm_pdf(x: float) -> float:
    return (1.0 / math.sqrt(2.0 * math.pi)) * math.exp(-0.5 * x * x)


def black_scholes_greeks(
    spot: float,
    strike: float,
    time_to_expiry_years: float,
    volatility: float,
    risk_free_rate: float = 0.065,
    option_type: str = "CE",
) -> dict[str, float]:
    """Analytical European Black-Scholes price & Greeks for index options.

    Theta is expressed per calendar day; Vega is per 1% volatility move.
    """
    opt = option_type.upper()
    if spot <= 0 or strike <= 0 or time_to_expiry_years <= 0 or volatility <= 0:
        intrinsic = max(0.0, spot - strike) if opt == "CE" else max(0.0, strike - spot)
        return {"price": round(intrinsic, 2), "delta": 1.0 if (opt == "CE" and spot > strike) else (-1.0 if (opt == "PE" and strike > spot) else 0.0), "gamma": 0.0, "theta": 0.0, "vega": 0.0}

    sqrt_t = math.sqrt(time_to_expiry_years)
    d1 = (math.log(spot / strike) + (risk_free_rate + 0.5 * volatility * volatility) * time_to_expiry_years) / (volatility * sqrt_t)
    d2 = d1 - volatility * sqrt_t
    disc = math.exp(-risk_free_rate * time_to_expiry_years)
    pdf_d1 = _norm_pdf(d1)

    if opt == "CE":
        price = spot * _norm_cdf(d1) - strike * disc * _norm_cdf(d2)
        delta = _norm_cdf(d1)
        theta_annual = -(spot * pdf_d1 * volatility) / (2.0 * sqrt_t) - risk_free_rate * strike * disc * _norm_cdf(d2)
    else:
        price = strike * disc * _norm_cdf(-d2) - spot * _norm_cdf(-d1)
        delta = _norm_cdf(d1) - 1.0
        theta_annual = -(spot * pdf_d1 * volatility) / (2.0 * sqrt_t) + risk_free_rate * strike * disc * _norm_cdf(-d2)

    gamma = pdf_d1 / (spot * volatility * sqrt_t)
    vega_per_pct = (spot * pdf_d1 * sqrt_t) / 100.0
    theta_per_day = theta_annual / 365.0

    return {
        "price": round(max(0.0, price), 4),
        "delta": round(delta, 4),
        "gamma": round(gamma, 6),
        "theta": round(theta_per_day, 4),
        "vega": round(vega_per_pct, 4),
    }


def analyze_option_chain(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute PCR (OI & Volume), Max Pain strike, and Call/Put OI resistance/support walls."""
    if not rows:
        return {"pcr_oi": 0.0, "pcr_volume": 0.0, "max_pain": None, "call_oi_wall": None, "put_oi_wall": None}

    total_ce_oi = sum(int(r["ce"]["oi"]) for r in rows)
    total_pe_oi = sum(int(r["pe"]["oi"]) for r in rows)
    total_ce_vol = sum(int(r["ce"]["volume"]) for r in rows)
    total_pe_vol = sum(int(r["pe"]["volume"]) for r in rows)

    call_wall_row = max(rows, key=lambda r: int(r["ce"]["oi"]))
    put_wall_row = max(rows, key=lambda r: int(r["pe"]["oi"]))

    # Max Pain: strike minimizing total option writer payout at expiry.
    min_pain = None
    max_pain_strike = None
    for candidate in rows:
        k_exp = float(candidate["strike"])
        payout = 0.0
        for r in rows:
            k = float(r["strike"])
            ce_oi = float(r["ce"]["oi"])
            pe_oi = float(r["pe"]["oi"])
            if k_exp > k:
                payout += (k_exp - k) * ce_oi
            elif k_exp < k:
                payout += (k - k_exp) * pe_oi
        if min_pain is None or payout < min_pain:
            min_pain = payout
            max_pain_strike = k_exp

    return {
        "pcr_oi": round(total_pe_oi / total_ce_oi, 2) if total_ce_oi else 0.0,
        "pcr_volume": round(total_pe_vol / total_ce_vol, 2) if total_ce_vol else 0.0,
        "max_pain": max_pain_strike,
        "call_oi_wall": float(call_wall_row["strike"]),
        "put_oi_wall": float(put_wall_row["strike"]),
        "total_ce_oi": total_ce_oi,
        "total_pe_oi": total_pe_oi,
    }
