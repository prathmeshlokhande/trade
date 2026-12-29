"""Broker adapter registry & Telegram notification routes (zero secrets exposed)."""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import desc
from sqlalchemy.orm import Session

from backend.app.core.config import get_settings
from backend.app.core.security import mask_secret
from backend.app.db.models import BrokerConfig, Notification
from backend.app.db.session import get_db
from backend.app.engines.telegram_notifier import send_telegram_message
from backend.app.schemas.api import BrokerToggleRequest
from backend.app.services.audit_service import write_audit, write_notification

router = APIRouter(prefix="/api/v1/integrations", tags=["integrations"])


@router.get("/brokers")
def list_brokers(db: Session = Depends(get_db)):
    settings = get_settings()
    rows = db.query(BrokerConfig).order_by(BrokerConfig.id).all()
    items = []
    for r in rows:
        has_key, has_secret = settings.has_broker_keys(r.broker_code)
        items.append(
            {
                "broker_code": r.broker_code,
                "display_name": r.display_name,
                "is_enabled": r.is_enabled,
                "supports_live": r.supports_live,
                "credentials_configured": has_key and has_secret,
                "has_api_key": has_key,
                "has_api_secret": has_secret,
                "connection_status": r.connection_status,
                "compliance_notes": r.compliance_notes,
            }
        )
    return {
        "items": items,
        "security_note": "API keys and secrets are read server-side from environment variables only and are never returned to the browser.",
    }


@router.patch("/brokers/{broker_code}")
def toggle_broker(broker_code: str, payload: BrokerToggleRequest, db: Session = Depends(get_db)):
    row = db.query(BrokerConfig).filter(BrokerConfig.broker_code == broker_code.upper()).first()
    if not row:
        raise HTTPException(status_code=404, detail=f"Broker '{broker_code}' not found.")
    row.is_enabled = payload.is_enabled
    write_audit(
        db,
        action="BROKER_TOGGLED",
        resource=row.broker_code,
        details={"is_enabled": payload.is_enabled},
    )
    db.commit()
    return {
        "broker_code": row.broker_code,
        "is_enabled": row.is_enabled,
        "connection_status": row.connection_status,
        "note": "Toggling an adapter never activates LIVE trading.",
    }


@router.get("/notifications")
def list_notifications(db: Session = Depends(get_db)):
    settings = get_settings()
    rows = db.query(Notification).order_by(desc(Notification.id)).limit(100).all()
    return {
        "telegram": {
            "enabled": settings.telegram_enabled,
            "bot_token_configured": bool(settings.telegram_bot_token),
            "bot_token_masked": mask_secret(settings.telegram_bot_token),
            "chat_id_configured": bool(settings.telegram_chat_id),
            "status": "READY_PHASE_10" if (settings.telegram_bot_token and settings.telegram_chat_id) else "NOT_CONFIGURED",
        },
        "items": [
            {
                "id": r.id,
                "channel": r.channel,
                "event_type": r.event_type,
                "severity": r.severity,
                "title": r.title,
                "message": r.message,
                "status": r.status,
                "created_at": r.created_at.isoformat(),
            }
            for r in rows
        ],
    }


@router.post("/notifications/test")
def send_test_notification(db: Session = Depends(get_db)):
    """Record a test dashboard alert and send a Telegram test message if configured."""
    text = (
        "[TEST ALERT] AI ALGO TRADING PRO\n"
        "Trade BUY/SELL alerts are wired cleanly.\n"
        "Mode: PAPER_RESEARCH (LIVE_TRADING_ENABLED=false)"
    )
    tg = send_telegram_message(text)
    write_notification(
        db,
        event_type="ALERT_TEST",
        title="Test Trade Alert",
        message="Dashboard alert verified." + (" Telegram delivered!" if tg.get("sent") else " Telegram not configured yet (set TELEGRAM_ENABLED, TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID)."),
        severity="INFO",
        channel="DASHBOARD+TELEGRAM" if tg.get("sent") else "DASHBOARD",
    )
    db.commit()
    return {"dashboard_recorded": True, "telegram": tg}
