"""Strategy registry routes for all 20 quantitative strategy modules."""

import json
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from backend.app.db.models import Strategy
from backend.app.db.session import get_db
from backend.app.schemas.api import StrategyToggleRequest
from backend.app.services.audit_service import write_audit

router = APIRouter(prefix="/api/v1/strategies", tags=["strategies"])


@router.get("")
def list_strategies(db: Session = Depends(get_db)):
    rows = db.query(Strategy).order_by(Strategy.id).all()
    return {
        "items": [
            {
                "id": r.id,
                "code": r.code,
                "name": r.name,
                "category": r.category,
                "is_enabled": r.is_enabled,
                "is_implemented": r.is_implemented,
                "status": r.status,
                "parameters": json.loads(r.parameters_json or "{}"),
                "updated_at": r.updated_at.isoformat(),
            }
            for r in rows
        ]
    }


@router.patch("/{code}")
def toggle_strategy(code: str, payload: StrategyToggleRequest, db: Session = Depends(get_db)):
    row = db.query(Strategy).filter(Strategy.code == code.upper()).first()
    if not row:
        raise HTTPException(status_code=404, detail=f"Strategy '{code}' not found.")

    row.is_enabled = payload.is_enabled
    write_audit(
        db,
        action="STRATEGY_TOGGLED",
        resource=row.code,
        details={"is_enabled": payload.is_enabled, "is_implemented": row.is_implemented},
    )
    db.commit()
    return {
        "code": row.code,
        "name": row.name,
        "is_enabled": row.is_enabled,
        "is_implemented": row.is_implemented,
        "status": row.status,
        "note": "Strategy logic will execute once Phase 4 implementation is complete." if not row.is_implemented else "Active.",
    }
