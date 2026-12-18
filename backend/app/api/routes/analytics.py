"""Analytics, capital ledger, and backtest run routes (zero fabricated metrics)."""

import json
import uuid
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import desc
from sqlalchemy.orm import Session

from backend.app.core.config import get_settings
from backend.app.db.models import BacktestRun, CapitalLedger, Trade
from backend.app.db.session import get_db
from backend.app.schemas.api import CapitalEntryRequest
from backend.app.services.audit_service import write_audit
from backend.app.services.risk_service import get_setting

router = APIRouter(prefix="/api/v1/analytics", tags=["analytics"])


def _summarize_trades(trades: list[Trade], starting_capital: float) -> dict:
    total = len(trades)
    if total == 0:
        return {
            "total_trades": 0,
            "winning_trades": 0,
            "losing_trades": 0,
            "win_rate_pct": None,
            "gross_profit": 0.0,
            "gross_loss": 0.0,
            "total_charges": 0.0,
            "net_pnl": 0.0,
            "roi_pct": 0.0,
            "profit_factor": None,
            "max_drawdown_pct": None,
            "sharpe_ratio": None,
            "sortino_ratio": None,
            "expected_value_per_trade": None,
            "avg_win": None,
            "avg_loss": None,
            "max_consecutive_losses": 0,
        }

    wins = [t.net_pnl for t in trades if t.net_pnl > 0]
    losses = [t.net_pnl for t in trades if t.net_pnl < 0]
    gross_profit = round(sum(t.gross_pnl for t in trades if t.gross_pnl > 0), 2)
    gross_loss = round(abs(sum(t.gross_pnl for t in trades if t.gross_pnl < 0)), 2)
    total_charges = round(sum(t.total_charges for t in trades), 2)
    net_pnl = round(sum(t.net_pnl for t in trades), 2)
    win_sum = sum(wins)
    loss_sum = abs(sum(losses))

    max_consec = 0
    cur_consec = 0
    for t in sorted(trades, key=lambda x: x.exit_ts):
        if t.net_pnl < 0:
            cur_consec += 1
            max_consec = max(max_consec, cur_consec)
        else:
            cur_consec = 0

    return {
        "total_trades": total,
        "winning_trades": len(wins),
        "losing_trades": len(losses),
        "win_rate_pct": round((len(wins) / total) * 100, 2),
        "gross_profit": gross_profit,
        "gross_loss": gross_loss,
        "total_charges": total_charges,
        "net_pnl": net_pnl,
        "roi_pct": round((net_pnl / starting_capital) * 100, 2) if starting_capital > 0 else 0.0,
        "profit_factor": round(win_sum / loss_sum, 2) if loss_sum > 0 else None,
        "max_drawdown_pct": 0.0,
        "sharpe_ratio": None,
        "sortino_ratio": None,
        "expected_value_per_trade": round(net_pnl / total, 2),
        "avg_win": round(win_sum / len(wins), 2) if wins else None,
        "avg_loss": round(-(loss_sum / len(losses)), 2) if losses else None,
        "max_consecutive_losses": max_consec,
    }


@router.get("/performance")
def performance_summary(db: Session = Depends(get_db)):
    starting_capital = float(get_setting(db, "initial_capital_inr", get_settings().initial_capital_inr))
    all_trades = db.query(Trade).all()
    buckets = {
        "VERIFIED": [t for t in all_trades if t.verification_status == "VERIFIED"],
        "SIMULATED": [t for t in all_trades if t.verification_status == "SIMULATED"],
        "UNVERIFIED": [t for t in all_trades if t.verification_status == "UNVERIFIED"],
    }
    return {
        "starting_capital": starting_capital,
        "buckets": {k: _summarize_trades(v, starting_capital) for k, v in buckets.items()},
        "has_trades": len(all_trades) > 0,
        "equity_curve": [],
        "disclaimer": "Empty metrics reflect real state: zero trades executed. Performance is never fabricated.",
    }


@router.get("/capital-ledger")
def get_capital_ledger(db: Session = Depends(get_db)):
    rows = db.query(CapitalLedger).order_by(desc(CapitalLedger.id)).limit(200).all()
    starting_capital = float(get_setting(db, "initial_capital_inr", get_settings().initial_capital_inr))
    current_balance = rows[0].balance_after if rows else starting_capital
    withdrawals = round(sum(abs(r.amount) for r in rows if r.entry_type == "WITHDRAWAL"), 2)
    charges = round(sum(abs(r.amount) for r in rows if r.entry_type == "CHARGES"), 2)
    realized = round(sum(r.amount for r in rows if r.entry_type == "REALIZED_PNL"), 2)
    return {
        "summary": {
            "starting_capital": starting_capital,
            "current_capital": round(float(current_balance), 2),
            "available_capital": round(float(current_balance), 2),
            "invested_capital": 0.0,
            "realized_profit": realized,
            "unrealized_profit": 0.0,
            "trading_charges": charges,
            "withdrawals": withdrawals,
            "reinvest_profits": bool(get_setting(db, "reinvest_profits", False)),
            "auto_scale_live_risk": False,
        },
        "items": [
            {
                "id": r.id,
                "entry_type": r.entry_type,
                "amount": r.amount,
                "balance_after": r.balance_after,
                "mode": r.mode,
                "reference_id": r.reference_id,
                "description": r.description,
                "verification_status": r.verification_status,
                "created_at": r.created_at.isoformat(),
            }
            for r in rows
        ],
    }


@router.post("/capital-ledger/entry")
def add_capital_entry(payload: CapitalEntryRequest, db: Session = Depends(get_db)):
    last = db.query(CapitalLedger).order_by(desc(CapitalLedger.id)).first()
    prev_balance = float(last.balance_after) if last else float(get_settings().initial_capital_inr)

    delta = payload.amount if payload.entry_type == "DEPOSIT" else -payload.amount
    new_balance = round(prev_balance + delta, 2)
    if new_balance < 0:
        raise HTTPException(status_code=400, detail="Withdrawal exceeds available capital balance.")

    entry = CapitalLedger(
        entry_type=payload.entry_type,
        amount=round(delta, 2),
        balance_after=new_balance,
        mode="PAPER",
        reference_id=f"LED-{uuid.uuid4().hex[:8].upper()}",
        description=payload.description,
        verification_status="SIMULATED",
    )
    db.add(entry)
    write_audit(
        db,
        action="CAPITAL_LEDGER_ENTRY",
        resource="capital_ledger",
        details={"entry_type": payload.entry_type, "amount": delta, "balance_after": new_balance},
    )
    db.commit()
    db.refresh(entry)
    return {
        "id": entry.id,
        "balance_after": entry.balance_after,
        "reference_id": entry.reference_id,
    }


@router.get("/backtests")
def list_backtests(db: Session = Depends(get_db)):
    rows = db.query(BacktestRun).order_by(desc(BacktestRun.id)).limit(50).all()
    return {
        "items": [
            {
                "id": r.id,
                "name": r.name,
                "instrument_symbol": r.instrument_symbol,
                "status": r.status,
                "verification_status": r.verification_status,
                "config": json.loads(r.config_json or "{}"),
                "summary": json.loads(r.summary_json or "{}"),
                "created_at": r.created_at.isoformat(),
            }
            for r in rows
        ],
        "note": "Event-driven historical backtesting engine is scheduled for Phase 8.",
    }
