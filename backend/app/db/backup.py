"""Automatic JSON Backup & Safe Restore Engine for all 3 ledgers (PAPER, PAPER_RESEARCH, DEMO).

Preserves historical trades, positions, orders, and capital ledger entries across restarts
and provides verified round-trip backup restoration.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any
from sqlalchemy.orm import Session

from backend.app.db.models import (
    AuditLog,
    CapitalLedger,
    Instrument,
    Notification,
    Order,
    Position,
    RiskEvent,
    Signal,
    SystemLog,
    Trade,
)

DEFAULT_BACKUP_DIR = Path("backups")


def _parse_dt(val: str | None) -> datetime | None:
    if not val:
        return None
    dt = datetime.fromisoformat(val.replace("Z", "+00:00"))
    return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _norm_ts(dt: datetime) -> str:
    utc_dt = dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    return utc_dt.replace(microsecond=0).isoformat()


def create_ledger_backup(db: Session, backup_dir: Path | str = DEFAULT_BACKUP_DIR) -> dict[str, Any]:
    """Snapshot all capital_ledger, orders, positions, and trades without modifying DB."""
    out_dir = Path(backup_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    ts_slug = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    path = out_dir / f"trading_backup_{ts_slug}.json"

    inst_map = {i.id: i.symbol for i in db.query(Instrument).all()}
    payload = {
        "schema_version": "2.0",
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "capital_ledger": [
            {
                "reference_id": r.reference_id,
                "entry_type": r.entry_type,
                "amount": float(r.amount),
                "balance_after": float(r.balance_after),
                "mode": r.mode,
                "description": r.description,
                "verification_status": r.verification_status,
                "created_at": r.created_at.isoformat(),
            }
            for r in db.query(CapitalLedger).order_by(CapitalLedger.id).all()
        ],
        "orders": [
            {
                "idempotency_key": o.idempotency_key,
                "symbol": inst_map.get(o.instrument_id, "NIFTY"),
                "mode": o.mode,
                "trading_symbol": o.trading_symbol,
                "side": o.side,
                "order_type": o.order_type,
                "quantity": int(o.quantity),
                "lot_size": int(o.lot_size),
                "price": float(o.price),
                "stop_loss": float(o.stop_loss) if o.stop_loss is not None else None,
                "target_price": float(o.target_price) if o.target_price is not None else None,
                "status": o.status,
                "broker_order_id": o.broker_order_id,
                "data_source": o.data_source,
                "created_at": o.created_at.isoformat(),
            }
            for o in db.query(Order).order_by(Order.id).all()
        ],
        "positions": [
            {
                "symbol": inst_map.get(p.instrument_id, "NIFTY"),
                "mode": p.mode,
                "trading_symbol": p.trading_symbol,
                "option_type": p.option_type,
                "strike": float(p.strike),
                "expiry_date": p.expiry_date,
                "quantity": int(p.quantity),
                "lot_size": int(p.lot_size) if p.lot_size else None,
                "strategy_code": p.strategy_code,
                "verification_status": p.verification_status,
                "avg_entry_price": float(p.avg_entry_price),
                "current_price": float(p.current_price),
                "stop_loss": float(p.stop_loss),
                "trailing_stop": float(p.trailing_stop) if p.trailing_stop is not None else None,
                "target_price": float(p.target_price),
                "deployed_capital": float(p.deployed_capital),
                "unrealized_pnl": float(p.unrealized_pnl),
                "status": p.status,
                "opened_at": p.opened_at.isoformat(),
                "closed_at": p.closed_at.isoformat() if p.closed_at else None,
            }
            for p in db.query(Position).order_by(Position.id).all()
        ],
        "trades": [
            {
                "symbol": inst_map.get(t.instrument_id, "NIFTY"),
                "mode": t.mode,
                "strategy_code": t.strategy_code,
                "trading_symbol": t.trading_symbol,
                "option_type": t.option_type,
                "strike": float(t.strike),
                "expiry_date": t.expiry_date,
                "quantity": int(t.quantity),
                "entry_price": float(t.entry_price),
                "exit_price": float(t.exit_price),
                "gross_pnl": float(t.gross_pnl),
                "total_charges": float(t.total_charges),
                "net_pnl": float(t.net_pnl),
                "exit_reason": t.exit_reason,
                "verification_status": t.verification_status,
                "entry_ts": t.entry_ts.isoformat(),
                "exit_ts": t.exit_ts.isoformat(),
            }
            for t in db.query(Trade).order_by(Trade.id).all()
        ],
        "signals": [
            {
                "symbol": inst_map.get(s.instrument_id, "NIFTY"),
                "action": s.action,
                "option_symbol": s.option_symbol,
                "strike": float(s.strike) if s.strike is not None else None,
                "option_type": s.option_type,
                "expiry_date": s.expiry_date,
                "signal_score": float(s.signal_score) if s.signal_score is not None else None,
                "market_regime": s.market_regime,
                "timeframe": s.timeframe,
                "justification": s.justification,
                "risk_factors": s.risk_factors,
                "rejection_reason": s.rejection_reason,
                "data_source": s.data_source,
                "verification_status": s.verification_status,
                "created_at": s.created_at.isoformat(),
            }
            for s in db.query(Signal).order_by(Signal.id).all()
        ],
        "risk_events": [
            {
                "event_type": r.event_type,
                "severity": r.severity,
                "message": r.message,
                "details_json": r.details_json,
                "resolved": bool(r.resolved),
                "created_at": r.created_at.isoformat(),
            }
            for r in db.query(RiskEvent).order_by(RiskEvent.id).all()
        ],
        "notifications": [
            {
                "channel": n.channel,
                "event_type": n.event_type,
                "severity": n.severity,
                "title": n.title,
                "message": n.message,
                "status": n.status,
                "created_at": n.created_at.isoformat(),
            }
            for n in db.query(Notification).order_by(Notification.id).all()
        ],
        "audit_logs": [
            {
                "actor": a.actor,
                "action": a.action,
                "resource": a.resource,
                "status": a.status,
                "details_json": a.details_json,
                "created_at": a.created_at.isoformat(),
            }
            for a in db.query(AuditLog).order_by(AuditLog.id).all()
        ],
        "system_logs": [
            {
                "level": l.level,
                "module": l.module,
                "message": l.message,
                "metadata_json": l.metadata_json,
                "created_at": l.created_at.isoformat(),
            }
            for l in db.query(SystemLog).order_by(SystemLog.id).all()
        ],
    }
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return {
        "file": path.name,
        "path": str(path),
        "created_at_utc": payload["created_at_utc"],
        "counts": {
            "capital_ledger": len(payload["capital_ledger"]),
            "orders": len(payload["orders"]),
            "positions": len(payload["positions"]),
            "trades": len(payload["trades"]),
            "signals": len(payload["signals"]),
            "risk_events": len(payload["risk_events"]),
            "notifications": len(payload["notifications"]),
            "audit_logs": len(payload["audit_logs"]),
            "system_logs": len(payload["system_logs"]),
        },
    }


def list_backups(backup_dir: Path | str = DEFAULT_BACKUP_DIR) -> list[dict[str, Any]]:
    out_dir = Path(backup_dir)
    if not out_dir.exists():
        return []
    files = sorted(out_dir.glob("trading_backup_*.json"), reverse=True)
    return [
        {"file": f.name, "size_bytes": f.stat().st_size, "modified_utc": datetime.fromtimestamp(f.stat().st_mtime, tz=timezone.utc).isoformat()}
        for f in files[:30]
    ]


def restore_ledger_backup(db: Session, backup_path: Path | str) -> dict[str, Any]:
    """Idempotently restore missing ledger, order, position, and trade rows (never deletes existing data!)."""
    path = Path(backup_path)
    if not path.exists():
        raise FileNotFoundError(f"Backup file not found: {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    inst_by_sym = {i.symbol.upper(): i.id for i in db.query(Instrument).all()}
    default_inst_id = next(iter(inst_by_sym.values()), None)
    if default_inst_id is None:
        raise RuntimeError("Instruments table is empty; seed database before restoring backup.")

    restored = {
        "capital_ledger": 0,
        "orders": 0,
        "positions": 0,
        "trades": 0,
        "signals": 0,
        "risk_events": 0,
        "notifications": 0,
        "audit_logs": 0,
        "system_logs": 0,
    }

    existing_refs = {(r.mode, r.reference_id) for r in db.query(CapitalLedger).all() if r.reference_id}
    for r in data.get("capital_ledger", []):
        key = (r["mode"], r.get("reference_id"))
        if key[1] and key in existing_refs:
            continue
        db.add(
            CapitalLedger(
                reference_id=r.get("reference_id"),
                entry_type=r["entry_type"],
                amount=r["amount"],
                balance_after=r["balance_after"],
                mode=r["mode"],
                description=r["description"],
                verification_status=r["verification_status"],
                created_at=_parse_dt(r.get("created_at")) or datetime.now(timezone.utc),
            )
        )
        restored["capital_ledger"] += 1

    existing_idem = {o.idempotency_key for o in db.query(Order).all()}
    for o in data.get("orders", []):
        if o["idempotency_key"] in existing_idem:
            continue
        db.add(
            Order(
                idempotency_key=o["idempotency_key"],
                instrument_id=inst_by_sym.get(str(o.get("symbol", "")).upper(), default_inst_id),
                mode=o["mode"],
                trading_symbol=o["trading_symbol"],
                side=o["side"],
                order_type=o.get("order_type", "LIMIT"),
                quantity=o["quantity"],
                lot_size=o["lot_size"],
                price=o["price"],
                stop_loss=o.get("stop_loss"),
                target_price=o.get("target_price"),
                status=o["status"],
                broker_order_id=o.get("broker_order_id"),
                data_source=o.get("data_source", "BACKUP_RESTORE"),
                created_at=_parse_dt(o.get("created_at")) or datetime.now(timezone.utc),
            )
        )
        restored["orders"] += 1

    existing_trades = {(t.mode, t.trading_symbol, _norm_ts(t.entry_ts), _norm_ts(t.exit_ts)) for t in db.query(Trade).all()}
    for t in data.get("trades", []):
        entry_dt = _parse_dt(t.get("entry_ts")) or datetime.now(timezone.utc)
        exit_dt = _parse_dt(t.get("exit_ts")) or datetime.now(timezone.utc)
        tkey = (t["mode"], t["trading_symbol"], _norm_ts(entry_dt), _norm_ts(exit_dt))
        if tkey in existing_trades:
            continue
        db.add(
            Trade(
                instrument_id=inst_by_sym.get(str(t.get("symbol", "")).upper(), default_inst_id),
                mode=t["mode"],
                strategy_code=t["strategy_code"],
                trading_symbol=t["trading_symbol"],
                option_type=t["option_type"],
                strike=t["strike"],
                expiry_date=t["expiry_date"],
                quantity=t["quantity"],
                entry_price=t["entry_price"],
                exit_price=t["exit_price"],
                gross_pnl=t["gross_pnl"],
                total_charges=t["total_charges"],
                net_pnl=t["net_pnl"],
                exit_reason=t["exit_reason"],
                verification_status=t["verification_status"],
                entry_ts=entry_dt,
                exit_ts=exit_dt,
            )
        )
        restored["trades"] += 1

    existing_pos = {(p.mode, p.trading_symbol, _norm_ts(p.opened_at)) for p in db.query(Position).all()}
    for p in data.get("positions", []):
        open_dt = _parse_dt(p.get("opened_at")) or datetime.now(timezone.utc)
        pkey = (p["mode"], p["trading_symbol"], _norm_ts(open_dt))
        if pkey in existing_pos:
            continue
        db.add(
            Position(
                instrument_id=inst_by_sym.get(str(p.get("symbol", "")).upper(), default_inst_id),
                mode=p["mode"],
                trading_symbol=p["trading_symbol"],
                option_type=p["option_type"],
                strike=p["strike"],
                expiry_date=p["expiry_date"],
                quantity=p["quantity"],
                lot_size=p.get("lot_size"),
                strategy_code=p.get("strategy_code"),
                verification_status=p.get("verification_status"),
                avg_entry_price=p["avg_entry_price"],
                current_price=p["current_price"],
                stop_loss=p["stop_loss"],
                trailing_stop=p.get("trailing_stop"),
                target_price=p["target_price"],
                deployed_capital=p["deployed_capital"],
                unrealized_pnl=p.get("unrealized_pnl", 0.0),
                status=p["status"],
                opened_at=open_dt,
                closed_at=_parse_dt(p.get("closed_at")),
            )
        )
        restored["positions"] += 1

    # Operational & audit tables (v2.0 backups; safely skipped for v1.0 snapshots).
    existing_sig = {(s.action, s.option_symbol, _norm_ts(s.created_at)) for s in db.query(Signal).all()}
    for s in data.get("signals", []):
        dt = _parse_dt(s.get("created_at")) or datetime.now(timezone.utc)
        key = (s["action"], s.get("option_symbol"), _norm_ts(dt))
        if key in existing_sig:
            continue
        db.add(
            Signal(
                instrument_id=inst_by_sym.get(str(s.get("symbol", "")).upper(), default_inst_id),
                action=s["action"],
                option_symbol=s.get("option_symbol"),
                strike=s.get("strike"),
                option_type=s.get("option_type"),
                expiry_date=s.get("expiry_date"),
                signal_score=s.get("signal_score"),
                market_regime=s.get("market_regime", "UNCERTAIN"),
                timeframe=s.get("timeframe", "5m"),
                justification=s.get("justification", ""),
                risk_factors=s.get("risk_factors", ""),
                rejection_reason=s.get("rejection_reason", ""),
                data_source=s.get("data_source", "BACKUP_RESTORE"),
                verification_status=s.get("verification_status", "BACKUP_RESTORE"),
                created_at=dt,
            )
        )
        restored["signals"] += 1

    existing_re = {(r.event_type, r.message, _norm_ts(r.created_at)) for r in db.query(RiskEvent).all()}
    for r in data.get("risk_events", []):
        dt = _parse_dt(r.get("created_at")) or datetime.now(timezone.utc)
        key = (r["event_type"], r["message"], _norm_ts(dt))
        if key in existing_re:
            continue
        db.add(
            RiskEvent(
                event_type=r["event_type"],
                severity=r.get("severity", "INFO"),
                message=r["message"],
                details_json=r.get("details_json", "{}"),
                resolved=bool(r.get("resolved", False)),
                created_at=dt,
            )
        )
        restored["risk_events"] += 1

    existing_notif = {(n.event_type, n.title, _norm_ts(n.created_at)) for n in db.query(Notification).all()}
    for n in data.get("notifications", []):
        dt = _parse_dt(n.get("created_at")) or datetime.now(timezone.utc)
        key = (n["event_type"], n["title"], _norm_ts(dt))
        if key in existing_notif:
            continue
        db.add(
            Notification(
                channel=n.get("channel", "DASHBOARD"),
                event_type=n["event_type"],
                severity=n.get("severity", "INFO"),
                title=n["title"],
                message=n["message"],
                status=n.get("status", "RECORDED"),
                created_at=dt,
            )
        )
        restored["notifications"] += 1

    existing_audit = {(a.action, a.resource, _norm_ts(a.created_at)) for a in db.query(AuditLog).all()}
    for a in data.get("audit_logs", []):
        dt = _parse_dt(a.get("created_at")) or datetime.now(timezone.utc)
        key = (a["action"], a["resource"], _norm_ts(dt))
        if key in existing_audit:
            continue
        db.add(
            AuditLog(
                actor=a.get("actor", "system"),
                action=a["action"],
                resource=a["resource"],
                status=a.get("status", "OK"),
                details_json=a.get("details_json", "{}"),
                created_at=dt,
            )
        )
        restored["audit_logs"] += 1

    existing_logs = {(l.level, l.module, l.message, _norm_ts(l.created_at)) for l in db.query(SystemLog).all()}
    for l in data.get("system_logs", []):
        dt = _parse_dt(l.get("created_at")) or datetime.now(timezone.utc)
        key = (l["level"], l["module"], l["message"], _norm_ts(dt))
        if key in existing_logs:
            continue
        db.add(
            SystemLog(
                level=l["level"],
                module=l["module"],
                message=l["message"],
                metadata_json=l.get("metadata_json", "{}"),
                created_at=dt,
            )
        )
        restored["system_logs"] += 1

    db.commit()
    return {"file": path.name, "restored": restored}


def convert_render_snapshot_to_backup(snapshot_path: Path | str, out_path: Path | str | None = None) -> dict[str, Any]:
    """Convert an exported API snapshot (`live_paper`, `ledger`, `orders`, `positions`) into canonical backup JSON."""
    src = Path(snapshot_path)
    raw = json.loads(src.read_text(encoding="utf-8"))
    if "trades" in raw and "capital_ledger" in raw:
        # Already canonical backup format.
        return raw

    lp = raw.get("live_paper") or {}
    ledger_items = (raw.get("ledger") or {}).get("items") or []
    order_items = (raw.get("orders") or {}).get("items") or []
    pos_items = (raw.get("positions") or {}).get("items") or []
    trade_items = lp.get("all_trades") or []

    def _infer_symbol(trading_symbol: str) -> str:
        return (trading_symbol or "NIFTY").split(" ")[0].upper()

    canonical = {
        "schema_version": "1.0",
        "source": f"API_SNAPSHOT:{src.name}",
        "created_at_utc": lp.get("updated_at_utc") or datetime.now(timezone.utc).isoformat(),
        "capital_ledger": [
            {
                "reference_id": r.get("reference_id"),
                "entry_type": r["entry_type"],
                "amount": float(r["amount"]),
                "balance_after": float(r["balance_after"]),
                "mode": r["mode"],
                "description": r["description"],
                "verification_status": r.get("verification_status", "UPSTOX_V2_REST"),
                "created_at": r["created_at"],
            }
            for r in sorted(ledger_items, key=lambda x: int(x.get("id", 0)))
        ],
        "orders": [
            {
                "idempotency_key": o["idempotency_key"],
                "symbol": _infer_symbol(o.get("trading_symbol", "")),
                "mode": o["mode"],
                "trading_symbol": o["trading_symbol"],
                "side": o["side"],
                "order_type": o.get("order_type", "LIMIT"),
                "quantity": int(o["quantity"]),
                "lot_size": int(o.get("lot_size") or o["quantity"]),
                "price": float(o["price"]),
                "stop_loss": float(o["stop_loss"]) if o.get("stop_loss") is not None else None,
                "target_price": float(o["target_price"]) if o.get("target_price") is not None else None,
                "status": o["status"],
                "broker_order_id": o.get("broker_order_id"),
                "data_source": o.get("data_source", "UPSTOX_V2_REST"),
                "created_at": o["created_at"],
            }
            for o in sorted(order_items, key=lambda x: int(x.get("id", 0)))
        ],
        "positions": [
            {
                "symbol": _infer_symbol(p.get("trading_symbol", "")),
                "mode": p["mode"],
                "trading_symbol": p["trading_symbol"],
                "option_type": p["option_type"],
                "strike": float(p["strike"]),
                "expiry_date": p["expiry_date"],
                "quantity": int(p["quantity"]),
                "lot_size": int(p.get("lot_size") or p["quantity"]),
                "strategy_code": p.get("strategy_code") or "EMA50_ENGULFING",
                "verification_status": p.get("verification_status") or "UPSTOX_V2_REST",
                "avg_entry_price": float(p["avg_entry_price"]),
                "current_price": float(p["current_price"]),
                "stop_loss": float(p["stop_loss"]),
                "trailing_stop": float(p["trailing_stop"]) if p.get("trailing_stop") is not None else None,
                "target_price": float(p["target_price"]) if p.get("target_price") is not None else 0.0,
                "deployed_capital": float(p["deployed_capital"]),
                "unrealized_pnl": float(p.get("unrealized_pnl", 0.0)),
                "status": p["status"],
                "opened_at": p["opened_at"],
                "closed_at": p.get("closed_at"),
            }
            for p in sorted(pos_items, key=lambda x: int(x.get("id", 0)))
        ],
        "trades": [
            {
                "symbol": t.get("symbol") or _infer_symbol(t.get("trading_symbol", "")),
                "mode": t["mode"],
                "strategy_code": t["strategy_code"],
                "trading_symbol": t["trading_symbol"],
                "option_type": t["option_type"],
                "strike": float(t["strike"]),
                "expiry_date": t["expiry_date"],
                "quantity": int(t["quantity"]),
                "entry_price": float(t["entry_price"]),
                "exit_price": float(t["exit_price"]),
                "gross_pnl": float(t["gross_pnl"]),
                "total_charges": float(t["total_charges"]),
                "net_pnl": float(t["net_pnl"]),
                "exit_reason": t["exit_reason"],
                "verification_status": t.get("verification_status", "UPSTOX_V2_REST"),
                "entry_ts": t["entry_ts"],
                "exit_ts": t["exit_ts"],
            }
            for t in sorted(trade_items, key=lambda x: int(x.get("id", 0)))
        ],
    }
    if out_path is not None:
        Path(out_path).write_text(json.dumps(canonical, indent=2), encoding="utf-8")
    return canonical
