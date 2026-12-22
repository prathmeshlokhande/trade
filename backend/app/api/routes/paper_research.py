"""REST routes for isolated UNRESTRICTED PAPER RESEARCH MODE (LIVE permanently blocked)."""

from pathlib import Path
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
import pandas as pd

from backend.app.db.session import get_db
from backend.app.engines.dynamic_exits import compare_dynamic_exit_methods
from backend.app.engines.paper_research import (
    DEFAULT_EXIT_METHOD,
    MODE_NAME,
    get_research_config,
    get_research_dashboard,
    submit_research_entry,
    tick_research_position,
)
from backend.app.engines.strategies import OpeningRangeBreakoutStrategy, SupportResistanceBreakoutStrategy

router = APIRouter(prefix="/api/v1/paper-research", tags=["paper-research"])


class ResearchEntryRequest(BaseModel):
    symbol: str = Field(default="NIFTY")
    option_type: str = Field(pattern="^(CE|PE)$")
    strike: float = Field(gt=0)
    expiry_date: str = Field(min_length=8, max_length=16)
    entry_price: float = Field(gt=0)
    technical_stop_loss: float = Field(gt=0)
    bid: float = Field(gt=0)
    ask: float = Field(gt=0)
    volume: int = Field(ge=0, default=0)
    open_interest: int = Field(ge=0, default=0)
    strategy_code: str = Field(default="ORB")
    exit_method: str = Field(default=DEFAULT_EXIT_METHOD)
    data_source_label: str = Field(default="UPSTOX_V2_REST")
    exchange_timestamp: str | None = None
    idempotency_key: str | None = None
    signal_bar_ts: int | None = None
    requested_mode: str = Field(default=MODE_NAME)


class ResearchTickRequest(BaseModel):
    ltp: float = Field(gt=0)
    atr_option: float | None = Field(default=None, gt=0)
    swing_low: float | None = Field(default=None, gt=0)
    trend_reversed: bool = False
    exit_method: str = Field(default=DEFAULT_EXIT_METHOD)


@router.get("/config")
def research_config():
    return get_research_config()


@router.get("/dashboard")
def research_dashboard(db: Session = Depends(get_db)):
    return get_research_dashboard(db)


@router.post("/enter")
def research_enter(payload: ResearchEntryRequest, db: Session = Depends(get_db)):
    from datetime import datetime, timezone

    data = payload.model_dump()
    raw_ts = data.pop("exchange_timestamp", None)
    parsed_ts = None
    if raw_ts:
        try:
            dt = datetime.fromisoformat(raw_ts.replace("Z", "+00:00"))
            parsed_ts = dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            parsed_ts = None
    data["exchange_timestamp"] = parsed_ts
    try:
        res = submit_research_entry(db, **data, _allow_test_fixture=False)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    if not res.get("accepted"):
        raise HTTPException(status_code=422, detail=res)
    return res


@router.post("/positions/{position_id}/tick")
def research_tick(position_id: int, payload: ResearchTickRequest, db: Session = Depends(get_db)):
    res = tick_research_position(db, position_id=position_id, **payload.model_dump())
    if res.get("action") == "NOT_FOUND":
        raise HTTPException(status_code=404, detail=f"Open PAPER_RESEARCH position {position_id} not found.")
    return res


@router.get("/exit-comparison")
def exit_method_comparison():
    """Compare all 5 dynamic exit methods on identical entries using real saved NIFTY 5m index moves (delta 0.5 proxy)."""
    csv_path = Path("data/historical/NIFTY_5m_real.csv")
    if not csv_path.exists():
        return {"data_source": "UNAVAILABLE", "rankings": [], "note": "Historical CSV not present."}

    df = pd.read_csv(csv_path).tail(600).reset_index(drop=True)
    paths = []
    strats = [OpeningRangeBreakoutStrategy(), SupportResistanceBreakoutStrategy()]
    for i in range(55, len(df) - 18, 4):
        window = df.iloc[max(0, i - 60) : i + 1]
        for s in strats:
            sig = s.evaluate(window)
            if sig.action in ("BUY CALL", "BUY PUT"):
                base_spot = float(df["open"].iloc[i + 1])
                direction = 1.0 if sig.action == "BUY CALL" else -1.0
                # ATM delta-0.50 proxy path — explicitly labeled SIMULATED_OPTION_PROXY!
                prices = [max(10.0, round(120.0 + (float(df["close"].iloc[j]) - base_spot) * 0.5 * direction, 2)) for j in range(i + 1, min(len(df), i + 16))]
                if len(prices) >= 3:
                    revs = [k for k in range(2, len(prices)) if prices[k] < prices[k - 1] < prices[k - 2]]
                    paths.append({"prices": prices, "initial_stop": round(prices[0] * 0.92, 2), "quantity": 75, "atr_option": 6.0, "reversal_bars": revs})
                break

    if not paths:
        return {"data_source": "SIMULATED_OPTION_PROXY (NIFTY_5m_real)", "entries_tested": 0, "rankings": []}

    rankings = compare_dynamic_exit_methods(entry_paths=paths, initial_capital=25000.0, exchange="NSE")
    return {
        "data_source": "SIMULATED_OPTION_PROXY (READ-ONLY historical benchmark from NIFTY_5m_real.csv)",
        "research_only": True,
        "creates_paper_entries": False,
        "disclaimer": "Delta-0.50 proxy benchmark ONLY — NEVER used for actual market-data paper execution.",
        "entries_tested": len(paths),
        "rankings": rankings,
    }
