"""Automatic JSON Backup & Safe Restore Engine (Schema v2.0) for all 3 ledgers (PAPER, PAPER_RESEARCH, DEMO).

Exports and idempotently restores all 9 core data-bearing tables:
  1. capital_ledger
  2. orders
  3. positions
  4. trades
  5. signals
  6. risk_events
  7. notifications
  8. audit_logs
  9. system_logs
Plus the 2 durable signal-pipeline audit tables:
  10. signal_evaluations
  11. signal_pipeline_events

Integrity guarantees:
- Preserves and strictly restores foreign keys: Signal.strategy_id, Order.signal_id,
  Trade.order_id, and AuditLog.user_id (never silently converts valid references to NULL).
- Never silently assigns a default instrument when a referenced instrument symbol is missing.
- Preserves full UTC timestamp precision (including microseconds).
- Updates deduplication sets immediately as rows are inserted (prevents intra-file duplicates).
- Avoids false deduplication of distinct same-second events.
- Rolls back atomically if any foreign-key or reference check fails.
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
    SignalEvaluation,
    SignalPipelineEvent,
    Strategy,
    SystemLog,
    Trade,
    User,
)

DEFAULT_BACKUP_DIR = Path("backups")


def _parse_dt(val: str | None) -> datetime | None:
    if not val:
        return None
    dt = datetime.fromisoformat(val.replace("Z", "+00:00"))
    return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _norm_ts(dt: datetime | None) -> str | None:
    """Normalize a datetime to full-precision UTC ISO-8601 (preserving microseconds)."""
    if dt is None:
        return None
    utc_dt = dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    return utc_dt.isoformat()


def _require_instrument_id(inst_by_sym: dict[str, int], symbol: Any, record_desc: str) -> int:
    sym = str(symbol or "").strip().upper()
    if not sym:
        raise ValueError(f"Missing instrument symbol for {record_desc}; refusing silent fallback.")
    inst_id = inst_by_sym.get(sym)
    if inst_id is None:
        raise ValueError(
            f"Missing referenced Instrument '{sym}' for {record_desc}; refusing silent fallback."
        )
    return inst_id


def _optional_instrument_id(inst_by_sym: dict[str, int], symbol: Any, record_desc: str) -> int | None:
    if symbol is None or not str(symbol).strip():
        return None
    return _require_instrument_id(inst_by_sym, symbol, record_desc)


def create_ledger_backup(db: Session, backup_dir: Path | str = DEFAULT_BACKUP_DIR) -> dict[str, Any]:
    """Snapshot all 9 core data-bearing tables plus durable signal pipeline tables without modifying DB."""
    out_dir = Path(backup_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    ts_slug = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S_%fZ")
    path = out_dir / f"trading_backup_{ts_slug}.json"

    inst_map = {i.id: i.symbol for i in db.query(Instrument).all()}
    strat_map = {s.id: s.code for s in db.query(Strategy).all()}
    user_map = {u.id: u.username for u in db.query(User).all()}
    signals_rows = db.query(Signal).order_by(Signal.id).all()
    orders_rows = db.query(Order).order_by(Order.id).all()
    trades_rows = db.query(Trade).order_by(Trade.id).all()

    sig_ref_map: dict[int, dict[str, Any]] = {}
    for s in signals_rows:
        sig_sym = inst_map.get(s.instrument_id)
        if sig_sym is None:
            raise ValueError(f"Signal id={s.id} references missing instrument_id={s.instrument_id}.")
        sig_ref_map[s.id] = {
            "source_id": s.id,
            "symbol": sig_sym,
            "action": s.action,
            "option_symbol": s.option_symbol,
            "created_at": _norm_ts(s.created_at),
        }

    order_idem_map: dict[int, str] = {o.id: o.idempotency_key for o in orders_rows}

    def _inst_sym(inst_id: int | None, record_desc: str, required: bool = True) -> str | None:
        if inst_id is None:
            if required:
                raise ValueError(f"{record_desc} is missing required instrument_id.")
            return None
        sym = inst_map.get(inst_id)
        if sym is None:
            raise ValueError(f"{record_desc} references missing instrument_id={inst_id}.")
        return sym

    payload = {
        "schema_version": "2.0",
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "capital_ledger": [
            {
                "source_id": r.id,
                "reference_id": r.reference_id,
                "entry_type": r.entry_type,
                "amount": float(r.amount),
                "balance_after": float(r.balance_after),
                "mode": r.mode,
                "description": r.description,
                "verification_status": r.verification_status,
                "created_at": _norm_ts(r.created_at),
            }
            for r in db.query(CapitalLedger).order_by(CapitalLedger.id).all()
        ],
        "signals": [
            {
                "source_id": s.id,
                "symbol": _inst_sym(s.instrument_id, f"Signal(id={s.id})"),
                "strategy_id": s.strategy_id,
                "strategy_code": strat_map.get(s.strategy_id) if s.strategy_id is not None else None,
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
                "created_at": _norm_ts(s.created_at),
            }
            for s in signals_rows
        ],
        "orders": [
            {
                "source_id": o.id,
                "idempotency_key": o.idempotency_key,
                "symbol": _inst_sym(o.instrument_id, f"Order(id={o.id}, key={o.idempotency_key})"),
                "signal_id": o.signal_id,
                "signal_ref": sig_ref_map.get(o.signal_id) if o.signal_id is not None else None,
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
                "created_at": _norm_ts(o.created_at),
                "updated_at": _norm_ts(o.updated_at),
            }
            for o in orders_rows
        ],
        "positions": [
            {
                "source_id": p.id,
                "symbol": _inst_sym(p.instrument_id, f"Position(id={p.id}, sym={p.trading_symbol})"),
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
                "opened_at": _norm_ts(p.opened_at),
                "closed_at": _norm_ts(p.closed_at),
            }
            for p in db.query(Position).order_by(Position.id).all()
        ],
        "trades": [
            {
                "source_id": t.id,
                "symbol": _inst_sym(t.instrument_id, f"Trade(id={t.id}, sym={t.trading_symbol})"),
                "order_id": t.order_id,
                "order_idempotency_key": order_idem_map.get(t.order_id) if t.order_id is not None else None,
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
                "entry_ts": _norm_ts(t.entry_ts),
                "exit_ts": _norm_ts(t.exit_ts),
            }
            for t in trades_rows
        ],
        "risk_events": [
            {
                "source_id": r.id,
                "event_type": r.event_type,
                "severity": r.severity,
                "message": r.message,
                "details_json": r.details_json,
                "resolved": bool(r.resolved),
                "created_at": _norm_ts(r.created_at),
            }
            for r in db.query(RiskEvent).order_by(RiskEvent.id).all()
        ],
        "notifications": [
            {
                "source_id": n.id,
                "channel": n.channel,
                "event_type": n.event_type,
                "severity": n.severity,
                "title": n.title,
                "message": n.message,
                "status": n.status,
                "created_at": _norm_ts(n.created_at),
            }
            for n in db.query(Notification).order_by(Notification.id).all()
        ],
        "audit_logs": [
            {
                "source_id": a.id,
                "user_id": a.user_id,
                "username": user_map.get(a.user_id) if a.user_id is not None else None,
                "actor": a.actor,
                "action": a.action,
                "resource": a.resource,
                "status": a.status,
                "details_json": a.details_json,
                "created_at": _norm_ts(a.created_at),
            }
            for a in db.query(AuditLog).order_by(AuditLog.id).all()
        ],
        "system_logs": [
            {
                "source_id": l.id,
                "level": l.level,
                "module": l.module,
                "message": l.message,
                "metadata_json": l.metadata_json,
                "created_at": _norm_ts(l.created_at),
            }
            for l in db.query(SystemLog).order_by(SystemLog.id).all()
        ],
        "signal_evaluations": [
            {
                "source_id": e.id,
                "eval_uid": e.eval_uid,
                "signal_uid": e.signal_uid,
                "symbol": e.symbol,
                "instrument_symbol": inst_map.get(e.instrument_id) if e.instrument_id is not None else None,
                "strategy_code": e.strategy_code,
                "direction": e.direction,
                "ema50_trend": e.ema50_trend,
                "ema50": float(e.ema50) if e.ema50 is not None else None,
                "close": float(e.close) if e.close is not None else None,
                "pullback": bool(e.pullback),
                "engulfing": bool(e.engulfing),
                "signal_generated": bool(e.signal_generated),
                "validation_result": e.validation_result,
                "rejection_reason": e.rejection_reason,
                "data_provider": e.data_provider,
                "exchange_timestamp": _norm_ts(e.exchange_timestamp),
                "data_age_seconds": float(e.data_age_seconds) if e.data_age_seconds is not None else None,
                "bar_ts": int(e.bar_ts) if e.bar_ts is not None else None,
                "trade_id": e.trade_id,
                "timestamp_ist": e.timestamp_ist,
                "created_at": _norm_ts(e.created_at),
            }
            for e in db.query(SignalEvaluation).order_by(SignalEvaluation.id).all()
        ],
        "signal_pipeline_events": [
            {
                "source_id": ev.id,
                "event_uid": ev.event_uid,
                "signal_uid": ev.signal_uid,
                "stage": ev.stage,
                "mode": ev.mode,
                "symbol": ev.symbol,
                "instrument_symbol": inst_map.get(ev.instrument_id) if ev.instrument_id is not None else None,
                "contract": ev.contract,
                "direction": ev.direction,
                "strategy_code": ev.strategy_code,
                "data_provider": ev.data_provider,
                "exchange_timestamp": _norm_ts(ev.exchange_timestamp),
                "data_age_seconds": float(ev.data_age_seconds) if ev.data_age_seconds is not None else None,
                "reason": ev.reason,
                "trade_id": ev.trade_id,
                "details_json": ev.details_json,
                "timestamp_ist": ev.timestamp_ist,
                "created_at": _norm_ts(ev.created_at),
            }
            for ev in db.query(SignalPipelineEvent).order_by(SignalPipelineEvent.id).all()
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
            "signal_evaluations": len(payload["signal_evaluations"]),
            "signal_pipeline_events": len(payload["signal_pipeline_events"]),
        },
    }


def list_backups(backup_dir: Path | str = DEFAULT_BACKUP_DIR) -> list[dict[str, Any]]:
    out_dir = Path(backup_dir)
    if not out_dir.exists():
        return []
    files = sorted(out_dir.glob("trading_backup_*.json"), reverse=True)
    return [
        {
            "file": f.name,
            "size_bytes": f.stat().st_size,
            "modified_utc": datetime.fromtimestamp(f.stat().st_mtime, tz=timezone.utc).isoformat(),
        }
        for f in files[:30]
    ]


def restore_ledger_backup(db: Session, backup_path: Path | str) -> dict[str, Any]:
    """Idempotently restore all 9 core tables + 2 durable signal pipeline tables without deleting data.

    Enforces strict referential integrity:
    - Never silently assigns a default instrument on missing/unknown symbols.
    - Preserves Signal.strategy_id, Order.signal_id, Trade.order_id, and AuditLog.user_id.
    - Fails safely (rolls back) with exact record details if any referenced entity is missing.
    """
    path = Path(backup_path)
    if not path.exists():
        raise FileNotFoundError(f"Backup file not found: {path}")
    data = json.loads(path.read_text(encoding="utf-8"))

    inst_by_sym = {i.symbol.upper(): i.id for i in db.query(Instrument).all()}
    if not inst_by_sym:
        raise RuntimeError("Instruments table is empty; seed database before restoring backup.")
    strategy_by_code = {s.code.upper(): s.id for s in db.query(Strategy).all()}
    strategy_ids = {s.id for s in db.query(Strategy).all()}
    user_by_username = {u.username: u.id for u in db.query(User).all()}
    user_ids = {u.id for u in db.query(User).all()}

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
        "signal_evaluations": 0,
        "signal_pipeline_events": 0,
    }

    try:
        # 1. capital_ledger
        existing_led_ref: set[tuple[str, str]] = set()
        existing_led_natural: set[tuple[Any, ...]] = set()
        for r in db.query(CapitalLedger).all():
            if r.reference_id:
                existing_led_ref.add((r.mode, r.reference_id))
            else:
                existing_led_natural.add(
                    (r.mode, r.entry_type, round(float(r.amount), 2), round(float(r.balance_after), 2), r.description, _norm_ts(r.created_at))
                )
        for r in data.get("capital_ledger", []):
            created_dt = _parse_dt(r.get("created_at")) or datetime.now(timezone.utc)
            ref = r.get("reference_id")
            if ref:
                rkey = (r["mode"], ref)
                if rkey in existing_led_ref:
                    continue
                existing_led_ref.add(rkey)
            else:
                nkey = (r["mode"], r["entry_type"], round(float(r["amount"]), 2), round(float(r["balance_after"]), 2), r["description"], _norm_ts(created_dt))
                if nkey in existing_led_natural:
                    continue
                existing_led_natural.add(nkey)
            db.add(
                CapitalLedger(
                    reference_id=ref,
                    entry_type=r["entry_type"],
                    amount=r["amount"],
                    balance_after=r["balance_after"],
                    mode=r["mode"],
                    description=r["description"],
                    verification_status=r["verification_status"],
                    created_at=created_dt,
                )
            )
            restored["capital_ledger"] += 1

        # 2. signals (requires instruments & strategies; builds signal_id_map for orders)
        signal_id_map: dict[int, int] = {}
        sig_nat_to_id: dict[tuple[Any, ...], int] = {}
        existing_sig_keys: set[tuple[Any, ...]] = set()
        inst_id_to_sym = {v: k for k, v in inst_by_sym.items()}
        for s in db.query(Signal).all():
            ts_str = _norm_ts(s.created_at)
            s_nat = (inst_id_to_sym.get(s.instrument_id, ""), s.action, s.option_symbol, ts_str)
            sig_nat_to_id[s_nat] = s.id
            skey = (s.instrument_id, s.action, s.option_symbol, s.strike, s.option_type, s.expiry_date, s.rejection_reason, s.justification, ts_str)
            existing_sig_keys.add(skey)

        for s in data.get("signals", []):
            rec_desc = f"Signal(source_id={s.get('source_id')}, option={s.get('option_symbol')}, action={s.get('action')})"
            inst_id = _require_instrument_id(inst_by_sym, s.get("symbol"), rec_desc)
            dt = _parse_dt(s.get("created_at")) or datetime.now(timezone.utc)
            ts_str = _norm_ts(dt)
            s_code = s.get("strategy_code")
            s_src_strat_id = s.get("strategy_id")
            resolved_strat_id: int | None = None
            if s_code is not None or s_src_strat_id is not None:
                if s_code and str(s_code).upper() in strategy_by_code:
                    resolved_strat_id = strategy_by_code[str(s_code).upper()]
                elif s_code is None and s_src_strat_id in strategy_ids:
                    resolved_strat_id = int(s_src_strat_id)
                else:
                    raise ValueError(
                        f"Missing referenced Strategy for {rec_desc}: strategy_code={s_code!r}, strategy_id={s_src_strat_id!r}."
                    )

            skey = (
                inst_id,
                s["action"],
                s.get("option_symbol"),
                s.get("strike"),
                s.get("option_type"),
                s.get("expiry_date"),
                s.get("rejection_reason", ""),
                s.get("justification", ""),
                ts_str,
            )
            s_nat = (str(s.get("symbol", "")).strip().upper(), s["action"], s.get("option_symbol"), ts_str)
            if skey in existing_sig_keys:
                matched_id = sig_nat_to_id.get(s_nat)
                if s.get("source_id") is not None and matched_id is not None:
                    signal_id_map[int(s["source_id"])] = matched_id
                continue

            obj = Signal(
                instrument_id=inst_id,
                strategy_id=resolved_strat_id,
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
            db.add(obj)
            db.flush()
            existing_sig_keys.add(skey)
            sig_nat_to_id[s_nat] = obj.id
            if s.get("source_id") is not None:
                signal_id_map[int(s["source_id"])] = obj.id
            restored["signals"] += 1

        # 3. orders (requires instruments & signals; builds order_id_map & order_by_idem for trades)
        order_by_idem: dict[str, int] = {o.idempotency_key: o.id for o in db.query(Order).all()}
        order_id_map: dict[int, int] = {}
        existing_idem = set(order_by_idem.keys())
        existing_sig_ids = {row[0] for row in db.query(Signal.id).all()}

        for o in data.get("orders", []):
            idem = o["idempotency_key"]
            rec_desc = f"Order(source_id={o.get('source_id')}, idempotency_key={idem})"
            inst_id = _require_instrument_id(inst_by_sym, o.get("symbol"), rec_desc)
            if idem in existing_idem:
                if o.get("source_id") is not None:
                    order_id_map[int(o["source_id"])] = order_by_idem[idem]
                continue

            o_sig_id = o.get("signal_id")
            o_sig_ref = o.get("signal_ref")
            resolved_sig_id: int | None = None
            if o_sig_id is not None or o_sig_ref is not None:
                if o_sig_id is not None and int(o_sig_id) in signal_id_map:
                    resolved_sig_id = signal_id_map[int(o_sig_id)]
                elif isinstance(o_sig_ref, dict):
                    ref_ts = _norm_ts(_parse_dt(o_sig_ref.get("created_at")))
                    ref_nat = (str(o_sig_ref.get("symbol", "")).strip().upper(), o_sig_ref.get("action"), o_sig_ref.get("option_symbol"), ref_ts)
                    resolved_sig_id = sig_nat_to_id.get(ref_nat)
                if resolved_sig_id is None and o_sig_id is not None and int(o_sig_id) in existing_sig_ids and o_sig_ref is None:
                    resolved_sig_id = int(o_sig_id)
                if resolved_sig_id is None:
                    raise ValueError(
                        f"Missing referenced Signal for {rec_desc}: signal_id={o_sig_id!r}, signal_ref={o_sig_ref!r}."
                    )

            created_dt = _parse_dt(o.get("created_at")) or datetime.now(timezone.utc)
            updated_dt = _parse_dt(o.get("updated_at")) or created_dt
            obj = Order(
                idempotency_key=idem,
                instrument_id=inst_id,
                signal_id=resolved_sig_id,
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
                created_at=created_dt,
                updated_at=updated_dt,
            )
            db.add(obj)
            db.flush()
            existing_idem.add(idem)
            order_by_idem[idem] = obj.id
            if o.get("source_id") is not None:
                order_id_map[int(o["source_id"])] = obj.id
            restored["orders"] += 1

        # 4. positions
        existing_pos = {(p.mode, p.trading_symbol, _norm_ts(p.opened_at)) for p in db.query(Position).all()}
        for p in data.get("positions", []):
            rec_desc = f"Position(source_id={p.get('source_id')}, sym={p.get('trading_symbol')})"
            inst_id = _require_instrument_id(inst_by_sym, p.get("symbol"), rec_desc)
            open_dt = _parse_dt(p.get("opened_at")) or datetime.now(timezone.utc)
            pkey = (p["mode"], p["trading_symbol"], _norm_ts(open_dt))
            if pkey in existing_pos:
                continue
            db.add(
                Position(
                    instrument_id=inst_id,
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
            existing_pos.add(pkey)
            restored["positions"] += 1

        # 5. trades (requires instruments & orders; builds trade_id_map for signal pipeline tables)
        existing_trades: dict[tuple[Any, ...], int] = {
            (t.mode, t.trading_symbol, t.strategy_code, _norm_ts(t.entry_ts), _norm_ts(t.exit_ts), round(float(t.net_pnl), 2)): t.id
            for t in db.query(Trade).all()
        }
        existing_order_ids = {row[0] for row in db.query(Order.id).all()}
        trade_id_map: dict[int, int] = {}

        for t in data.get("trades", []):
            rec_desc = f"Trade(source_id={t.get('source_id')}, sym={t.get('trading_symbol')})"
            inst_id = _require_instrument_id(inst_by_sym, t.get("symbol"), rec_desc)
            entry_dt = _parse_dt(t.get("entry_ts")) or datetime.now(timezone.utc)
            exit_dt = _parse_dt(t.get("exit_ts")) or datetime.now(timezone.utc)
            tkey = (
                t["mode"],
                t["trading_symbol"],
                t["strategy_code"],
                _norm_ts(entry_dt),
                _norm_ts(exit_dt),
                round(float(t["net_pnl"]), 2),
            )
            if tkey in existing_trades:
                if t.get("source_id") is not None:
                    trade_id_map[int(t["source_id"])] = existing_trades[tkey]
                continue

            t_order_id = t.get("order_id")
            t_order_idem = t.get("order_idempotency_key")
            resolved_order_id: int | None = None
            if t_order_idem is not None or t_order_id is not None:
                if t_order_idem and t_order_idem in order_by_idem:
                    resolved_order_id = order_by_idem[t_order_idem]
                elif t_order_id is not None and int(t_order_id) in order_id_map:
                    resolved_order_id = order_id_map[int(t_order_id)]
                elif t_order_idem is None and t_order_id is not None and int(t_order_id) in existing_order_ids:
                    resolved_order_id = int(t_order_id)
                else:
                    raise ValueError(
                        f"Missing referenced Order for {rec_desc}: order_id={t_order_id!r}, order_idempotency_key={t_order_idem!r}."
                    )

            obj = Trade(
                instrument_id=inst_id,
                order_id=resolved_order_id,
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
            db.add(obj)
            db.flush()
            existing_trades[tkey] = obj.id
            if t.get("source_id") is not None:
                trade_id_map[int(t["source_id"])] = obj.id
            restored["trades"] += 1

        # 6. risk_events
        existing_re = {
            (r.event_type, r.severity, r.message, r.details_json, _norm_ts(r.created_at))
            for r in db.query(RiskEvent).all()
        }
        for r in data.get("risk_events", []):
            dt = _parse_dt(r.get("created_at")) or datetime.now(timezone.utc)
            sev = r.get("severity", "INFO")
            djson = r.get("details_json", "{}")
            key = (r["event_type"], sev, r["message"], djson, _norm_ts(dt))
            if key in existing_re:
                continue
            db.add(
                RiskEvent(
                    event_type=r["event_type"],
                    severity=sev,
                    message=r["message"],
                    details_json=djson,
                    resolved=bool(r.get("resolved", False)),
                    created_at=dt,
                )
            )
            existing_re.add(key)
            restored["risk_events"] += 1

        # 7. notifications
        existing_notif = {
            (n.channel, n.event_type, n.severity, n.title, n.message, _norm_ts(n.created_at))
            for n in db.query(Notification).all()
        }
        for n in data.get("notifications", []):
            dt = _parse_dt(n.get("created_at")) or datetime.now(timezone.utc)
            chan = n.get("channel", "DASHBOARD")
            sev = n.get("severity", "INFO")
            key = (chan, n["event_type"], sev, n["title"], n["message"], _norm_ts(dt))
            if key in existing_notif:
                continue
            db.add(
                Notification(
                    channel=chan,
                    event_type=n["event_type"],
                    severity=sev,
                    title=n["title"],
                    message=n["message"],
                    status=n.get("status", "RECORDED"),
                    created_at=dt,
                )
            )
            existing_notif.add(key)
            restored["notifications"] += 1

        # 8. audit_logs (strictly restores AuditLog.user_id)
        existing_audit = {
            (a.actor, a.action, a.resource, a.status, a.details_json, _norm_ts(a.created_at))
            for a in db.query(AuditLog).all()
        }
        for a in data.get("audit_logs", []):
            dt = _parse_dt(a.get("created_at")) or datetime.now(timezone.utc)
            rec_desc = f"AuditLog(source_id={a.get('source_id')}, action={a.get('action')}, resource={a.get('resource')})"
            a_username = a.get("username")
            a_user_id = a.get("user_id")
            resolved_user_id: int | None = None
            if a_username is not None or a_user_id is not None:
                if a_username and a_username in user_by_username:
                    resolved_user_id = user_by_username[a_username]
                elif a_username is None and a_user_id in user_ids:
                    resolved_user_id = int(a_user_id)
                else:
                    raise ValueError(
                        f"Missing referenced User for {rec_desc}: username={a_username!r}, user_id={a_user_id!r}."
                    )

            actor = a.get("actor", "system")
            status = a.get("status", "OK")
            djson = a.get("details_json", "{}")
            key = (actor, a["action"], a["resource"], status, djson, _norm_ts(dt))
            if key in existing_audit:
                continue
            db.add(
                AuditLog(
                    user_id=resolved_user_id,
                    actor=actor,
                    action=a["action"],
                    resource=a["resource"],
                    status=status,
                    details_json=djson,
                    created_at=dt,
                )
            )
            existing_audit.add(key)
            restored["audit_logs"] += 1

        # 9. system_logs
        existing_logs = {
            (l.level, l.module, l.message, l.metadata_json, _norm_ts(l.created_at))
            for l in db.query(SystemLog).all()
        }
        for l in data.get("system_logs", []):
            dt = _parse_dt(l.get("created_at")) or datetime.now(timezone.utc)
            mjson = l.get("metadata_json", "{}")
            key = (l["level"], l["module"], l["message"], mjson, _norm_ts(dt))
            if key in existing_logs:
                continue
            db.add(
                SystemLog(
                    level=l["level"],
                    module=l["module"],
                    message=l["message"],
                    metadata_json=mjson,
                    created_at=dt,
                )
            )
            existing_logs.add(key)
            restored["system_logs"] += 1

        # 10. signal_evaluations (durable evaluations history)
        existing_trade_ids = {row[0] for row in db.query(Trade.id).all()}
        existing_eval_uids = {row[0] for row in db.query(SignalEvaluation.eval_uid).all()}
        for e in data.get("signal_evaluations", []):
            euid = e["eval_uid"]
            if euid in existing_eval_uids:
                continue
            rec_desc = f"SignalEvaluation(eval_uid={euid})"
            inst_id = _optional_instrument_id(inst_by_sym, e.get("instrument_symbol"), rec_desc)
            t_ref = e.get("trade_id")
            resolved_trade_id: int | None = None
            if t_ref is not None:
                if int(t_ref) in trade_id_map:
                    resolved_trade_id = trade_id_map[int(t_ref)]
                elif int(t_ref) in existing_trade_ids:
                    resolved_trade_id = int(t_ref)
                else:
                    raise ValueError(f"Missing referenced Trade for {rec_desc}: trade_id={t_ref!r}.")
            db.add(
                SignalEvaluation(
                    eval_uid=euid,
                    signal_uid=e.get("signal_uid"),
                    instrument_id=inst_id,
                    symbol=e["symbol"],
                    strategy_code=e["strategy_code"],
                    direction=e.get("direction", "NONE"),
                    ema50_trend=e.get("ema50_trend", "UNKNOWN"),
                    ema50=e.get("ema50"),
                    close=e.get("close"),
                    pullback=bool(e.get("pullback", False)),
                    engulfing=bool(e.get("engulfing", False)),
                    signal_generated=bool(e.get("signal_generated", False)),
                    validation_result=e["validation_result"],
                    rejection_reason=e.get("rejection_reason", ""),
                    data_provider=e.get("data_provider"),
                    exchange_timestamp=_parse_dt(e.get("exchange_timestamp")),
                    data_age_seconds=e.get("data_age_seconds"),
                    bar_ts=e.get("bar_ts"),
                    trade_id=resolved_trade_id,
                    timestamp_ist=e["timestamp_ist"],
                    created_at=_parse_dt(e.get("created_at")) or datetime.now(timezone.utc),
                )
            )
            existing_eval_uids.add(euid)
            restored["signal_evaluations"] += 1

        # 11. signal_pipeline_events (durable pipeline transition history)
        existing_ev_uids = {row[0] for row in db.query(SignalPipelineEvent.event_uid).all()}
        for ev in data.get("signal_pipeline_events", []):
            evuid = ev["event_uid"]
            if evuid in existing_ev_uids:
                continue
            rec_desc = f"SignalPipelineEvent(event_uid={evuid})"
            inst_id = _optional_instrument_id(inst_by_sym, ev.get("instrument_symbol"), rec_desc)
            t_ref = ev.get("trade_id")
            resolved_trade_id = None
            if t_ref is not None:
                if int(t_ref) in trade_id_map:
                    resolved_trade_id = trade_id_map[int(t_ref)]
                elif int(t_ref) in existing_trade_ids:
                    resolved_trade_id = int(t_ref)
                else:
                    raise ValueError(f"Missing referenced Trade for {rec_desc}: trade_id={t_ref!r}.")
            db.add(
                SignalPipelineEvent(
                    event_uid=evuid,
                    signal_uid=ev.get("signal_uid"),
                    stage=ev["stage"],
                    mode=ev.get("mode", "PAPER_RESEARCH"),
                    instrument_id=inst_id,
                    symbol=ev["symbol"],
                    contract=ev["contract"],
                    direction=ev.get("direction", "NONE"),
                    strategy_code=ev.get("strategy_code", "EMA50_ENGULFING"),
                    data_provider=ev.get("data_provider"),
                    exchange_timestamp=_parse_dt(ev.get("exchange_timestamp")),
                    data_age_seconds=ev.get("data_age_seconds"),
                    reason=ev.get("reason", ""),
                    trade_id=resolved_trade_id,
                    details_json=ev.get("details_json", "{}"),
                    timestamp_ist=ev["timestamp_ist"],
                    created_at=_parse_dt(ev.get("created_at")) or datetime.now(timezone.utc),
                )
            )
            existing_ev_uids.add(evuid)
            restored["signal_pipeline_events"] += 1

        db.commit()
    except Exception:
        db.rollback()
        raise

    return {"file": path.name, "restored": restored}


def convert_render_snapshot_to_backup(snapshot_path: Path | str, out_path: Path | str | None = None) -> dict[str, Any]:
    """Convert an exported API snapshot (`live_paper`, `ledger`, `orders`, `positions`) into canonical backup JSON."""
    src = Path(snapshot_path)
    raw = json.loads(src.read_text(encoding="utf-8"))
    if "trades" in raw and "capital_ledger" in raw:
        return raw

    lp = raw.get("live_paper") or {}
    ledger_items = (raw.get("ledger") or {}).get("items") or []
    order_items = (raw.get("orders") or {}).get("items") or []
    pos_items = (raw.get("positions") or {}).get("items") or []
    trade_items = lp.get("all_trades") or []

    def _infer_symbol(trading_symbol: str) -> str:
        return (trading_symbol or "").split(" ")[0].upper()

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
