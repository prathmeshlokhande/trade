"""System health, overview KPIs, operating mode, risk config, kill switch, settings, and logs."""

import json
from datetime import datetime, timezone
from pathlib import Path
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import desc
from sqlalchemy.orm import Session

from backend.app.core.config import get_settings
from backend.app.db.backup import DEFAULT_BACKUP_DIR, create_ledger_backup, list_backups, restore_ledger_backup
from backend.app.db.models import AuditLog, BrokerConfig, CapitalLedger, Position, SystemLog, SystemSetting, Trade
from backend.app.db.session import get_db
from backend.app.schemas.api import KillSwitchRequest, ModeChangeRequest, RiskConfigUpdate, SettingUpdateRequest
from backend.app.api.routes.market import get_verified_market_status
from backend.app.engines.paper_research import build_live_paper_snapshot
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
def overview(
    mode: str = Query(default="PAPER_RESEARCH", pattern="^(PAPER_RESEARCH|PAPER|DEMO)$"),
    db: Session = Depends(get_db),
):
    snap = build_live_paper_snapshot(db, mode)
    s = snap["summary"]
    cfg = snap["config"]
    brokers = db.query(BrokerConfig).all()
    connected_live_brokers = [b.display_name for b in brokers if b.connection_status == "CONNECTED_VERIFIED"]
    kill_active = bool(get_setting(db, "kill_switch_active", False))
    wl = feed_manager.get_watchlist()
    max_age = max(
        (i["data_age_seconds"] for i in wl["items"] if i.get("data_age_seconds") is not None),
        default=None,
    )
    trades = snap["all_trades"]
    base_risk = get_risk_config(db)
    if mode == "PAPER_RESEARCH":
        risk_payload = {
            **base_risk,
            "initial_capital_inr": cfg["initial_virtual_capital_inr"],
            "max_risk_per_trade_inr": None,
            "max_daily_loss_inr": None,
            "max_trades_per_day": None,
            "signal_based_unlimited": True,
            "max_simultaneous_positions": cfg["max_simultaneous_positions"],
            "intraday_squareoff_time_ist": cfg["mandatory_eod_squareoff_ist"],
            "options_buying_only": True,
            "badge": cfg["badge"],
        }
    else:
        risk_payload = {
            **base_risk,
            "initial_capital_inr": s["starting_capital"],
            "signal_based_unlimited": False,
        }

    return {
        "selected_mode": mode,
        "cards": {
            "current_capital": s["current_capital"],
            "starting_capital": s["starting_capital"],
            "todays_pnl": s["todays_pnl"],
            "realized_pnl": s["realized_pnl"],
            "unrealized_pnl": s["unrealized_pnl"],
            "unrealized_gross_pnl": s["unrealized_gross_pnl"],
            "total_charges": s["total_charges"],
            "total_pnl": s["total_net_pnl"],
            "available_balance": s["available_capital"],
            "deployed_capital": s["invested_capital"],
            "active_positions": s["open_positions"],
            "trades_today": s["trades_today"],
            "winning_trades": s["winning_trades"],
            "losing_trades": s["losing_trades"],
            "win_rate_pct": s["win_rate_pct"],
            "max_drawdown_pct": s["max_drawdown_pct"],
            "profit_factor": s["net_profit_factor"],
            "gross_profit_factor": s["gross_profit_factor"],
            "net_profit_factor": s["net_profit_factor"],
            "total_trades": s["total_trades"],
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
            "verified_trades": sum(1 for t in trades if t["verification_status"] in ("VERIFIED", "UPSTOX_V2_REST", "UPSTOX_V3_WS")),
            "simulated_trades": sum(1 for t in trades if t["verification_status"] == "SIMULATED"),
            "unverified_trades": sum(1 for t in trades if t["verification_status"] == "UNVERIFIED"),
            "note": f"Isolated {mode} ledger summary." if trades else f"No closed trades recorded in {mode} ledger yet.",
        },
        "risk_config": risk_payload,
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


class RestoreBackupRequest(BaseModel):
    file: str = Field(min_length=5, max_length=120)


@router.get("/backups")
def get_backups(db: Session = Depends(get_db)):
    dialect = db.bind.dialect.name if db.bind else "unknown"
    is_sqlite = dialect == "sqlite"
    return {
        "database_dialect": dialect,
        "durable_postgres_active": dialect == "postgresql",
        "persistence_note": (
            "Managed PostgreSQL active — data persists across deployments and restarts."
            if not is_sqlite
            else "SQLite active. On Render Free tier, local disk is ephemeral across redeploys; set DATABASE_URL to a managed PostgreSQL URL for durable persistence."
        ),
        "items": list_backups(DEFAULT_BACKUP_DIR),
    }


@router.post("/backups/create")
def create_backup_route(db: Session = Depends(get_db)):
    info = create_ledger_backup(db, DEFAULT_BACKUP_DIR)
    write_audit(db, action="LEDGER_BACKUP_CREATED", resource=info["file"], status="OK", details=info["counts"])
    db.commit()
    return info


@router.post("/backups/restore")
def restore_backup_route(payload: RestoreBackupRequest, db: Session = Depends(get_db)):
    # Strict path traversal guard: allow ONLY basename inside DEFAULT_BACKUP_DIR.
    safe_name = Path(payload.file).name
    if safe_name != payload.file or not safe_name.startswith("trading_backup_") or not safe_name.endswith(".json"):
        raise HTTPException(status_code=400, detail="Invalid backup filename.")
    target = (DEFAULT_BACKUP_DIR / safe_name).resolve()
    if target.parent != DEFAULT_BACKUP_DIR.resolve():
        raise HTTPException(status_code=400, detail="Backup path outside backup directory is forbidden.")
    if not target.exists():
        raise HTTPException(status_code=404, detail=f"Backup file not found: {safe_name}")
    result = restore_ledger_backup(db, target)
    write_audit(db, action="LEDGER_BACKUP_RESTORED", resource=safe_name, status="OK", details=result["restored"])
    db.commit()
    return result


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
