"""System health, overview KPIs, operating mode, risk config, kill switch, settings, and logs."""

import json
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import desc
from sqlalchemy.orm import Session

from backend.app.core.config import get_settings
from backend.app.db.models import AuditLog, BrokerConfig, CapitalLedger, Position, SystemLog, SystemSetting, Trade
from backend.app.db.session import get_db
from backend.app.schemas.api import KillSwitchRequest, ModeChangeRequest, RiskConfigUpdate, SettingUpdateRequest
from backend.app.api.routes.market import get_verified_market_status
from backend.app.engines.upstox_market_data import feed_manager
from backend.app.services.audit_service import write_audit, write_notification, write_risk_event, write_system_log
from backend.app.services.risk_service import evaluate_live_readiness, get_risk_config, get_setting, set_setting

router = APIRouter(prefix="/api/v1/system", tags=["system"])


def _compute_capital_balance(db: Session) -> float:
    last_entry = (
        db.query(CapitalLedger)
        .filter(CapitalLedger.mode == "PAPER")
        .order_by(desc(CapitalLedger.id))
        .first()
    )
    if last_entry:
        return round(float(last_entry.balance_after), 2)
    return float(get_settings().initial_capital_inr)


@router.get("/health")
def health(db: Session = Depends(get_db)):
    settings = get_settings()
    kill_active = bool(get_setting(db, "kill_switch_active", False))
    mode = str(get_setting(db, "trading_mode", "PAPER"))
    wl = feed_manager.get_watchlist()
    return {
        "status": "ok",
        "app_name": settings.app_name,
        "mode": "HALTED" if kill_active else mode,
        "live_trading_enabled": False,
        "kill_switch_active": kill_active,
        "data_source": wl["status"],
        "data_provider": wl["data_provider"],
        "is_live_data": wl["is_live_data"],
        "ws_connected": wl["ws_connected"],
        "ws_state": wl["ws_state"],
        "token_configured": wl["token_configured"],
        "database_dialect": db.bind.dialect.name if db.bind else "unknown",
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
    }


@router.get("/overview")
def overview(db: Session = Depends(get_db)):
    settings = get_settings()
    current_capital = _compute_capital_balance(db)
    starting_capital = float(get_setting(db, "initial_capital_inr", settings.initial_capital_inr))
    active_positions = db.query(Position).filter(Position.mode == "PAPER", Position.status == "OPEN").all()
    deployed = round(sum(float(p.deployed_capital) for p in active_positions), 2)
    unrealized_pnl = round(sum(float(p.unrealized_pnl) for p in active_positions), 2)
    available_balance = round(max(0.0, current_capital - deployed), 2)

    trades = db.query(Trade).filter(Trade.mode == "PAPER").all()
    total_trades = len(trades)
    realized_pnl = round(sum(float(t.net_pnl) for t in trades), 2)
    gross_profit = sum(float(t.net_pnl) for t in trades if t.net_pnl > 0)
    gross_loss = abs(sum(float(t.net_pnl) for t in trades if t.net_pnl < 0))
    wins = sum(1 for t in trades if t.net_pnl > 0)

    win_rate = round((wins / total_trades) * 100, 2) if total_trades > 0 else None
    profit_factor = round(gross_profit / gross_loss, 2) if gross_loss > 0 else None
    peak = starting_capital
    eq = starting_capital
    dd_pct = 0.0
    for t in sorted(trades, key=lambda x: x.exit_ts):
        eq += float(t.net_pnl)
        peak = max(peak, eq)
        if peak > 0:
            dd_pct = max(dd_pct, (peak - eq) / peak * 100.0)
    max_drawdown = None if total_trades == 0 else round(dd_pct, 2)

    today_utc = datetime.now(timezone.utc).date()
    today_pnl = round(
        sum(float(t.net_pnl) for t in trades if t.exit_ts.date() == today_utc) + unrealized_pnl,
        2,
    )

    brokers = db.query(BrokerConfig).all()
    connected_live_brokers = [b.display_name for b in brokers if b.connection_status == "CONNECTED_VERIFIED"]
    kill_active = bool(get_setting(db, "kill_switch_active", False))
    mode = str(get_setting(db, "trading_mode", "PAPER"))
    wl = feed_manager.get_watchlist()
    max_age = max(
        (i["data_age_seconds"] for i in wl["items"] if i.get("data_age_seconds") is not None),
        default=None,
    )

    return {
        "cards": {
            "current_capital": current_capital,
            "starting_capital": starting_capital,
            "todays_pnl": today_pnl,
            "total_pnl": round(realized_pnl + unrealized_pnl, 2),
            "available_balance": available_balance,
            "deployed_capital": deployed,
            "active_positions": len(active_positions),
            "win_rate_pct": win_rate,
            "max_drawdown_pct": max_drawdown,
            "profit_factor": profit_factor,
            "total_trades": total_trades,
            "market_status": get_verified_market_status(),
            "broker_connection_status": (
                "UPSTOX_READ_ONLY (WS CONNECTED)"
                if wl["ws_connected"]
                else ("CONNECTED" if connected_live_brokers else "DISCONNECTED (NO TOKEN)")
            ),
            "data_freshness": {
                "data_source": wl["status"],
                "data_provider": wl["data_provider"],
                "is_live_data": wl["is_live_data"],
                "label": wl["status"],
                "staleness_seconds": max_age,
                "ws_connected": wl["ws_connected"],
                "ws_state": wl["ws_state"],
                "token_configured": wl["token_configured"],
            },
            "operating_mode": "HALTED" if kill_active else mode,
            "kill_switch_active": kill_active,
        },
        "verification_summary": {
            "verified_trades": sum(1 for t in trades if t.verification_status == "VERIFIED"),
            "simulated_trades": sum(1 for t in trades if t.verification_status == "SIMULATED"),
            "unverified_trades": sum(1 for t in trades if t.verification_status == "UNVERIFIED"),
            "note": "No verified or backtested trades recorded yet." if total_trades == 0 else "Metrics segmented by verification status.",
        },
        "risk_config": get_risk_config(db),
        "live_readiness": evaluate_live_readiness(db),
    }


@router.get("/mode")
def get_mode(db: Session = Depends(get_db)):
    kill_active = bool(get_setting(db, "kill_switch_active", False))
    mode = str(get_setting(db, "trading_mode", "PAPER"))
    return {
        "mode": "HALTED" if kill_active else mode,
        "configured_mode": mode,
        "kill_switch_active": kill_active,
        "live_readiness": evaluate_live_readiness(db),
    }


@router.post("/mode/request")
def request_mode_change(payload: ModeChangeRequest, db: Session = Depends(get_db)):
    if payload.target_mode == "LIVE":
        readiness = evaluate_live_readiness(db)
        write_audit(
            db,
            action="LIVE_MODE_DENIED",
            resource="trading_mode",
            status="BLOCKED",
            details={"reason": "Safety gates not satisfied", "locked": readiness["locked"]},
        )
        write_risk_event(
            db,
            event_type="LIVE_ACTIVATION_BLOCKED",
            severity="WARN",
            message="Blocked attempt to activate LIVE trading while mandatory safety gates remain unsatisfied.",
            details={"gates_failed": [g["id"] for g in readiness["gates"] if not g["passed"]]},
        )
        db.commit()
        raise HTTPException(
            status_code=403,
            detail={
                "error": "LIVE TRADING is locked and disabled by default.",
                "live_readiness": readiness,
            },
        )

    set_setting(db, "trading_mode", payload.target_mode, category="SYSTEM")
    write_audit(
        db,
        action="MODE_CHANGED",
        resource="trading_mode",
        status="OK",
        details={"target_mode": payload.target_mode, "reason": payload.reason},
    )
    write_system_log(db, "INFO", "system", f"Operating mode changed to {payload.target_mode}.")
    db.commit()
    return {"mode": payload.target_mode, "message": f"Operating mode set to {payload.target_mode}."}


@router.get("/risk-config")
def read_risk_config(db: Session = Depends(get_db)):
    return get_risk_config(db)


@router.put("/risk-config")
def update_risk_config(payload: RiskConfigUpdate, db: Session = Depends(get_db)):
    if payload.max_daily_loss_inr < payload.max_risk_per_trade_inr:
        raise HTTPException(
            status_code=400,
            detail="max_daily_loss_inr must be greater than or equal to max_risk_per_trade_inr.",
        )

    set_setting(db, "max_risk_per_trade_inr", payload.max_risk_per_trade_inr, "RISK")
    set_setting(db, "max_daily_loss_inr", payload.max_daily_loss_inr, "RISK")
    set_setting(db, "max_trades_per_day", payload.max_trades_per_day, "RISK")
    set_setting(db, "min_risk_reward_ratio", payload.min_risk_reward_ratio, "RISK")
    set_setting(db, "max_simultaneous_positions", payload.max_simultaneous_positions, "RISK")
    set_setting(db, "intraday_squareoff_time_ist", payload.intraday_squareoff_time_ist, "RISK")

    write_audit(
        db,
        action="RISK_CONFIG_UPDATED",
        resource="risk_config",
        status="OK",
        details=payload.model_dump(),
    )
    write_system_log(db, "INFO", "risk", "Risk parameters updated.", payload.model_dump())
    db.commit()
    return get_risk_config(db)


@router.post("/kill-switch/activate")
def activate_kill_switch(payload: KillSwitchRequest, db: Session = Depends(get_db)):
    set_setting(db, "kill_switch_active", True, "RISK")
    set_setting(db, "kill_switch_reason", payload.reason, "RISK")
    write_risk_event(
        db,
        event_type="KILL_SWITCH_ACTIVATED",
        severity="CRITICAL",
        message=f"Emergency kill switch activated: {payload.reason}",
    )
    write_notification(
        db,
        event_type="EMERGENCY_SHUTDOWN",
        severity="CRITICAL",
        title="Emergency Kill Switch Activated",
        message=f"All new trade entries halted immediately. Reason: {payload.reason}",
    )
    write_audit(
        db,
        action="KILL_SWITCH_ACTIVATED",
        resource="risk_control",
        status="OK",
        details={"reason": payload.reason},
    )
    write_system_log(db, "CRITICAL", "risk", f"Kill switch activated: {payload.reason}")
    db.commit()
    return {"kill_switch_active": True, "reason": payload.reason}


@router.post("/kill-switch/reset")
def reset_kill_switch(payload: KillSwitchRequest, db: Session = Depends(get_db)):
    set_setting(db, "kill_switch_active", False, "RISK")
    set_setting(db, "kill_switch_reason", "", "RISK")
    write_risk_event(
        db,
        event_type="KILL_SWITCH_RESET",
        severity="INFO",
        message=f"Emergency kill switch reset: {payload.reason}",
        resolved=True,
    )
    write_audit(
        db,
        action="KILL_SWITCH_RESET",
        resource="risk_control",
        status="OK",
        details={"reason": payload.reason},
    )
    write_system_log(db, "INFO", "risk", f"Kill switch reset: {payload.reason}")
    db.commit()
    return {"kill_switch_active": False, "message": "Kill switch cleared. Operating mode remains PAPER."}


@router.get("/settings")
def list_settings(db: Session = Depends(get_db)):
    rows = db.query(SystemSetting).order_by(SystemSetting.category, SystemSetting.key).all()
    items = []
    for row in rows:
        try:
            val = json.loads(row.value_json)
        except json.JSONDecodeError:
            val = row.value_json
        items.append(
            {
                "key": row.key,
                "value": val,
                "category": row.category,
                "description": row.description,
                "updated_at": row.updated_at.isoformat(),
            }
        )
    return {"items": items}


@router.put("/settings/{key}")
def update_setting(key: str, payload: SettingUpdateRequest, db: Session = Depends(get_db)):
    protected_keys = {"live_trading_enabled", "trading_mode", "kill_switch_active", "auto_scale_live_risk"}
    if key in protected_keys:
        raise HTTPException(
            status_code=403,
            detail=f"Setting '{key}' is safety-protected and cannot be modified via generic settings endpoint.",
        )
    existing = db.query(SystemSetting).filter(SystemSetting.key == key).first()
    if not existing:
        raise HTTPException(status_code=404, detail=f"Setting '{key}' not found.")
    set_setting(db, key, payload.value, category=existing.category)
    write_audit(db, action="SETTING_UPDATED", resource=key, details={"value": payload.value})
    db.commit()
    return {"key": key, "value": payload.value}


@router.get("/logs")
def list_logs(
    level: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
):
    q = db.query(SystemLog)
    if level and level.upper() != "ALL":
        q = q.filter(SystemLog.level == level.upper())
    rows = q.order_by(desc(SystemLog.id)).limit(limit).all()
    return {
        "items": [
            {
                "id": r.id,
                "level": r.level,
                "module": r.module,
                "message": r.message,
                "metadata": json.loads(r.metadata_json or "{}"),
                "created_at": r.created_at.isoformat(),
            }
            for r in rows
        ]
    }


@router.get("/audit-logs")
def list_audit_logs(limit: int = Query(default=100, ge=1, le=500), db: Session = Depends(get_db)):
    rows = db.query(AuditLog).order_by(desc(AuditLog.id)).limit(limit).all()
    return {
        "items": [
            {
                "id": r.id,
                "actor": r.actor,
                "action": r.action,
                "resource": r.resource,
                "status": r.status,
                "details": json.loads(r.details_json or "{}"),
                "created_at": r.created_at.isoformat(),
            }
            for r in rows
        ]
    }
