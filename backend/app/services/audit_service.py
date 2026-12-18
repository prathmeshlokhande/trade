"""Audit log, system log, and notification helpers."""

import json
from sqlalchemy.orm import Session

from backend.app.db.models import AuditLog, Notification, RiskEvent, SystemLog


def write_audit(
    db: Session,
    action: str,
    resource: str,
    status: str = "OK",
    actor: str = "operator",
    details: dict | None = None,
) -> AuditLog:
    entry = AuditLog(
        actor=actor,
        action=action,
        resource=resource,
        status=status,
        details_json=json.dumps(details or {}),
    )
    db.add(entry)
    return entry


def write_system_log(
    db: Session,
    level: str,
    module: str,
    message: str,
    metadata: dict | None = None,
) -> SystemLog:
    entry = SystemLog(
        level=level.upper(),
        module=module,
        message=message,
        metadata_json=json.dumps(metadata or {}),
    )
    db.add(entry)
    return entry


def write_notification(
    db: Session,
    event_type: str,
    title: str,
    message: str,
    severity: str = "INFO",
    channel: str = "DASHBOARD",
) -> Notification:
    entry = Notification(
        channel=channel,
        event_type=event_type,
        severity=severity,
        title=title,
        message=message,
        status="RECORDED",
    )
    db.add(entry)
    return entry


def write_risk_event(
    db: Session,
    event_type: str,
    message: str,
    severity: str = "WARN",
    details: dict | None = None,
    resolved: bool = False,
) -> RiskEvent:
    entry = RiskEvent(
        event_type=event_type,
        severity=severity,
        message=message,
        details_json=json.dumps(details or {}),
        resolved=resolved,
    )
    db.add(entry)
    return entry
