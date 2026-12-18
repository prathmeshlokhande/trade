"""Engine endpoints: cost & sizing calculator, signal validator, paper trade lifecycle, health detail."""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.app.db.session import get_db
from backend.app.engines.charges import calculate_option_round_trip_charges
from backend.app.engines.data_providers import get_provider_comparison
from backend.app.engines.health_monitor import get_system_health_detail
from backend.app.engines.oms import recover_open_orders
from backend.app.engines.paper_trading import process_paper_price_tick, submit_paper_entry
from backend.app.engines.position_sizing import size_option_buy_position
from backend.app.engines.strategy_selector import select_best_decision
from backend.app.services.market_data import generate_simulated_candles
from backend.app.services.risk_service import get_risk_config
import pandas as pd

router = APIRouter(prefix="/api/v1/engines", tags=["engines"])


class CostPreviewRequest(BaseModel):
    entry_price: float = Field(gt=0)
    stop_loss_price: float = Field(gt=0)
    target_price: float = Field(gt=0)
    lot_size: int = Field(gt=0)
    available_capital: float = Field(gt=0, default=25000.0)
    max_risk_inr: float = Field(gt=0, default=250.0)
    exchange: str = Field(default="NSE", pattern="^(NSE|BSE)$")
    half_spread_points: float = Field(ge=0, default=0.25)


class PaperEntryRequest(BaseModel):
    symbol: str = Field(default="NIFTY")
    option_type: str = Field(pattern="^(CE|PE)$")
    strike: float = Field(gt=0)
    expiry_date: str = Field(min_length=8, max_length=16)
    entry_price: float = Field(gt=0)
    stop_loss_price: float = Field(gt=0)
    target_price: float = Field(gt=0)
    bid: float = Field(gt=0)
    ask: float = Field(gt=0)
    volume: int = Field(ge=0, default=25000)
    open_interest: int = Field(ge=0, default=150000)
    signal_score: float = Field(ge=0, le=1, default=0.75)
    idempotency_key: str | None = None


class PaperTickRequest(BaseModel):
    ltp: float = Field(gt=0)


@router.post("/risk-calculator")
def risk_and_charge_calculator(payload: CostPreviewRequest):
    sizing = size_option_buy_position(
        entry_price=payload.entry_price,
        stop_loss_price=payload.stop_loss_price,
        target_price=payload.target_price,
        lot_size=payload.lot_size,
        available_capital=payload.available_capital,
        max_risk_inr=payload.max_risk_inr,
        exchange=payload.exchange,
        half_spread_points=payload.half_spread_points,
    )
    sample_charges = calculate_option_round_trip_charges(
        entry_price=payload.entry_price,
        exit_price=payload.stop_loss_price,
        quantity=payload.lot_size,
        exchange=payload.exchange,
        half_spread_points=payload.half_spread_points,
    )
    return {"sizing": sizing, "one_lot_sl_charges": sample_charges}


@router.post("/paper/enter")
def paper_enter(payload: PaperEntryRequest, db: Session = Depends(get_db)):
    result = submit_paper_entry(db, **payload.model_dump())
    if not result.get("accepted"):
        raise HTTPException(status_code=422, detail=result)
    return result


@router.post("/paper/positions/{position_id}/tick")
def paper_tick(position_id: int, payload: PaperTickRequest, db: Session = Depends(get_db)):
    result = process_paper_price_tick(db, position_id=position_id, ltp=payload.ltp)
    if result.get("action") == "NOT_FOUND":
        raise HTTPException(status_code=404, detail=f"Open PAPER position {position_id} not found.")
    return result


@router.get("/orders/recovery")
def order_recovery_status(db: Session = Depends(get_db)):
    return recover_open_orders(db)


@router.get("/health-detail")
def health_detail(db: Session = Depends(get_db)):
    return {
        **get_system_health_detail(db),
        "risk_config": get_risk_config(db),
    }


@router.get("/providers")
def data_provider_comparison():
    return {
        "items": get_provider_comparison(),
        "policy": "Never silently replaces missing live data with SIMULATED prices.",
    }


@router.get("/strategies/evaluate")
def evaluate_strategies_on_simulated(symbol: str = "NIFTY", timeframe: str = "5m"):
    data = generate_simulated_candles(symbol=symbol, timeframe=timeframe, limit=90)
    df = pd.DataFrame(data["candles"])
    decision = select_best_decision(df, context={"vix": 13.8, "pcr_oi": 1.02})
    return {
        "symbol": symbol.upper(),
        "timeframe": timeframe,
        "data_source": "SIMULATED",
        "is_live_data": False,
        "warning": "Evaluated on SIMULATED placeholder bars ONLY — NOT a real trading signal.",
        **decision,
    }
