"""REST routes for Official Upstox Sandbox & Isolated Demo Trading Dashboard."""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.app.db.session import get_db
from backend.app.engines.auto_trader_loop import get_scheduler_status, run_single_auto_cycle
from backend.app.engines.demo_orchestrator import execute_demo_order, get_demo_dashboard, tick_demo_position

router = APIRouter(prefix="/api/v1/demo", tags=["demo-sandbox"])


class DemoOrderRequest(BaseModel):
    symbol: str = Field(default="NIFTY")
    option_type: str = Field(pattern="^(CE|PE)$")
    strike: float = Field(gt=0)
    expiry_date: str = Field(min_length=8, max_length=16)
    entry_price: float = Field(gt=0)
    stop_loss_price: float = Field(gt=0)
    target_price: float = Field(gt=0)
    bid: float = Field(gt=0)
    ask: float = Field(gt=0)
    strategy_code: str = Field(default="DEMO_AUTO")
    idempotency_key: str | None = None


class DemoTickRequest(BaseModel):
    ltp: float = Field(gt=0)


@router.get("/dashboard")
def demo_dashboard(db: Session = Depends(get_db)):
    return get_demo_dashboard(db)


@router.post("/orders/execute")
def demo_execute(payload: DemoOrderRequest, db: Session = Depends(get_db)):
    res = execute_demo_order(db, **payload.model_dump())
    if not res.get("accepted"):
        raise HTTPException(status_code=422, detail=res)
    return res


@router.post("/positions/{position_id}/tick")
def demo_tick(position_id: int, payload: DemoTickRequest, db: Session = Depends(get_db)):
    res = tick_demo_position(db, position_id=position_id, ltp=payload.ltp)
    if res.get("action") == "NOT_FOUND":
        raise HTTPException(status_code=404, detail=f"Open DEMO position {position_id} not found.")
    return res


@router.get("/auto-status")
def auto_scheduler_status():
    return get_scheduler_status()


@router.post("/auto-run-once")
def auto_scheduler_run_once():
    return run_single_auto_cycle()
