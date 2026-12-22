"""Trading records routes: signals, positions, orders, trades, risk events, live readiness."""

import json
from fastapi import APIRouter, Depends, Query
from sqlalchemy import desc
from sqlalchemy.orm import Session

from backend.app.db.models import Order, Position, RiskEvent, Signal, Trade
from backend.app.db.session import get_db
from backend.app.services.risk_service import evaluate_live_readiness

router = APIRouter(prefix="/api/v1/trading", tags=["trading"])


@router.get("/signals")
def list_signals(db: Session = Depends(get_db)):
    rows = db.query(Signal).order_by(desc(Signal.id)).limit(100).all()
    return {
        "items": [
            {
                "id": r.id,
                "action": r.action,
                "option_symbol": r.option_symbol,
                "strike": r.strike,
                "option_type": r.option_type,
                "expiry_date": r.expiry_date,
                "signal_score": r.signal_score,
                "market_regime": r.market_regime,
                "timeframe": r.timeframe,
                "justification": r.justification,
                "risk_factors": r.risk_factors,
                "rejection_reason": r.rejection_reason,
                "data_source": r.data_source,
                "verification_status": r.verification_status,
                "created_at": r.created_at.isoformat(),
            }
            for r in rows
        ],
        "note": "No live signals generated on SIMULATED data. Signal Engine arrives in Phase 4–5.",
    }


@router.get("/positions")
def list_positions(db: Session = Depends(get_db)):
    rows = db.query(Position).order_by(desc(Position.id)).all()
    return {
        "items": [
            {
                "id": r.id,
                "mode": r.mode,
                "trading_symbol": r.trading_symbol,
                "option_type": r.option_type,
                "strike": r.strike,
                "expiry_date": r.expiry_date,
                "quantity": r.quantity,
                "avg_entry_price": r.avg_entry_price,
                "current_price": r.current_price,
                "stop_loss": r.stop_loss,
                "trailing_stop": r.trailing_stop,
                "target_price": r.target_price,
                "deployed_capital": r.deployed_capital,
                "unrealized_pnl": r.unrealized_pnl,
                "status": r.status,
                "opened_at": r.opened_at.isoformat(),
            }
            for r in rows
        ]
    }


@router.get("/orders")
def list_orders(db: Session = Depends(get_db)):
    rows = db.query(Order).order_by(desc(Order.id)).limit(200).all()
    return {
        "items": [
            {
                "id": r.id,
                "idempotency_key": r.idempotency_key,
                "mode": r.mode,
                "trading_symbol": r.trading_symbol,
                "side": r.side,
                "order_type": r.order_type,
                "quantity": r.quantity,
                "lot_size": r.lot_size,
                "price": r.price,
                "stop_loss": r.stop_loss,
                "target_price": r.target_price,
                "status": r.status,
                "broker_order_id": r.broker_order_id,
                "data_source": r.data_source,
                "created_at": r.created_at.isoformat(),
            }
            for r in rows
        ]
    }


@router.get("/trades")
def list_trades(db: Session = Depends(get_db)):
    rows = db.query(Trade).order_by(desc(Trade.id)).limit(200).all()
    return {
        "items": [
            {
                "id": r.id,
                "mode": r.mode,
                "strategy_code": r.strategy_code,
                "trading_symbol": r.trading_symbol,
                "option_type": r.option_type,
                "strike": r.strike,
                "expiry_date": r.expiry_date,
                "quantity": r.quantity,
                "entry_price": r.entry_price,
                "exit_price": r.exit_price,
                "gross_pnl": r.gross_pnl,
                "total_charges": r.total_charges,
                "net_pnl": r.net_pnl,
                "exit_reason": r.exit_reason,
                "verification_status": r.verification_status,
                "entry_ts": r.entry_ts.isoformat(),
                "exit_ts": r.exit_ts.isoformat(),
            }
            for r in rows
        ]
    }


@router.get("/risk-events")
def list_risk_events(limit: int = Query(default=200, ge=1, le=1000), db: Session = Depends(get_db)):
    rows = db.query(RiskEvent).order_by(desc(RiskEvent.id)).limit(limit).all()
    return {
        "items": [
            {
                "id": r.id,
                "event_type": r.event_type,
                "severity": r.severity,
                "message": r.message,
                "details": json.loads(r.details_json or "{}"),
                "resolved": r.resolved,
                "created_at": r.created_at.isoformat(),
            }
            for r in rows
        ]
    }


@router.get("/live-readiness")
def live_readiness(db: Session = Depends(get_db)):
    return evaluate_live_readiness(db)
