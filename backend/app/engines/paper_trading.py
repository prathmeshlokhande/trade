"""Automated Paper Trading Engine (full entry -> MTM/BE/trail SL -> exit -> ledger lifecycle)."""

from datetime import datetime, timezone
import uuid
from sqlalchemy import desc
from sqlalchemy.orm import Session

from backend.app.core.constants import DEFAULT_SQUAREOFF_IST, IST
from backend.app.db.models import CapitalLedger, Instrument, Position, Trade
from backend.app.engines.charges import calculate_option_round_trip_charges
from backend.app.engines.event_bus import Event, event_bus
from backend.app.engines.oms import create_idempotent_order, transition_order
from backend.app.engines.signal_validation import validate_trade_setup
from backend.app.services.audit_service import write_audit, write_notification, write_risk_event
from backend.app.services.risk_service import get_risk_config


def _latest_balance(db: Session, fallback: float) -> float:
    last = db.query(CapitalLedger).order_by(desc(CapitalLedger.id)).first()
    return float(last.balance_after) if last else fallback


def _trades_and_loss_today(db: Session, now_utc: datetime) -> tuple[int, float]:
    today = now_utc.astimezone(IST).date()
    trades = db.query(Trade).filter(Trade.mode == "PAPER").all()
    todays = [t for t in trades if t.exit_ts.astimezone(IST).date() == today]
    net_today = sum(float(t.net_pnl) for t in todays)
    loss_so_far = max(0.0, -net_today)
    return len(todays), round(loss_so_far, 2)


def submit_paper_entry(
    db: Session,
    *,
    symbol: str,
    option_type: str,
    strike: float,
    expiry_date: str,
    entry_price: float,
    stop_loss_price: float,
    target_price: float,
    bid: float,
    ask: float,
    volume: int = 25000,
    open_interest: int = 150000,
    strategy_code: str = "PAPER_MANUAL",
    signal_score: float = 0.75,
    idempotency_key: str | None = None,
    now_utc: datetime | None = None,
) -> dict:
    """Validate risk gates and open a PAPER option-buying position (never places real orders)."""
    now = now_utc or datetime.now(timezone.utc)
    inst = db.query(Instrument).filter(Instrument.symbol == symbol.upper()).first()
    if not inst:
        return {"accepted": False, "decision": "NO TRADE", "rejection_reasons": ["UNKNOWN_INSTRUMENT"]}

    risk = get_risk_config(db)
    available = _latest_balance(db, risk["initial_capital_inr"])
    open_count = db.query(Position).filter(Position.status == "OPEN", Position.mode == "PAPER").count()
    trades_today, daily_loss = _trades_and_loss_today(db, now)

    validation = validate_trade_setup(
        mode="PAPER",
        data_source="SIMULATED",
        is_live_data=False,
        kill_switch_active=risk["kill_switch_active"],
        option_type=option_type,
        entry_price=entry_price,
        stop_loss_price=stop_loss_price,
        target_price=target_price,
        bid=bid,
        ask=ask,
        volume=volume,
        open_interest=open_interest,
        lot_size=inst.lot_size,
        available_capital=available,
        max_risk_inr=risk["max_risk_per_trade_inr"],
        min_net_rr=risk["min_risk_reward_ratio"],
        daily_loss_so_far=daily_loss,
        max_daily_loss_inr=risk["max_daily_loss_inr"],
        trades_today=trades_today,
        max_trades_per_day=risk["max_trades_per_day"],
        open_positions_count=open_count,
        max_simultaneous_positions=risk["max_simultaneous_positions"],
        exchange=inst.exchange,
        signal_score=signal_score,
    )

    if not validation["approved"]:
        write_risk_event(
            db,
            event_type="PAPER_ENTRY_REJECTED",
            severity="INFO",
            message=f"Rejected {symbol} {int(strike)} {option_type}: {', '.join(validation['rejection_reasons'])}",
            details=validation,
        )
        db.commit()
        return {"accepted": False, **validation}

    sizing = validation["sizing"]
    qty = sizing["quantity"]
    trading_symbol = f"{inst.symbol} {expiry_date} {int(strike)} {option_type.upper()}"
    idem_key = idempotency_key or f"PAPER-{uuid.uuid4().hex[:12].upper()}"

    order, created = create_idempotent_order(
        db,
        idempotency_key=idem_key,
        instrument_id=inst.id,
        trading_symbol=trading_symbol,
        side="BUY",
        quantity=qty,
        lot_size=inst.lot_size,
        price=entry_price,
        mode="PAPER",
        stop_loss=stop_loss_price,
        target_price=target_price,
        data_source="SIMULATED",
    )
    if not created:
        return {"accepted": True, "duplicate": True, "order_id": order.id, "trading_symbol": order.trading_symbol}

    transition_order(db, order, "SUBMITTED", broker_order_id=f"SIM-{order.id}")
    transition_order(db, order, "FILLED")

    pos = Position(
        instrument_id=inst.id,
        mode="PAPER",
        trading_symbol=trading_symbol,
        option_type=option_type.upper(),
        strike=strike,
        expiry_date=expiry_date,
        quantity=qty,
        avg_entry_price=entry_price,
        current_price=entry_price,
        stop_loss=stop_loss_price,
        trailing_stop=stop_loss_price,
        target_price=target_price,
        deployed_capital=sizing["deployed_capital"],
        unrealized_pnl=0.0,
        status="OPEN",
        opened_at=now,
    )
    db.add(pos)
    db.flush()

    write_notification(
        db,
        event_type="PAPER_ENTRY",
        title=f"PAPER BUY: {trading_symbol}",
        message=(
            f"Qty: {qty} | Entry: {entry_price:.2f} | SL: {stop_loss_price:.2f} | Target: {target_price:.2f} | "
            f"Capital: INR {sizing['deployed_capital']:.2f} | Planned Risk: INR {sizing['planned_loss_inr']:.2f} | "
            f"Net R:R: 1:{sizing['net_risk_reward_ratio']:.2f} [SIMULATED]"
        ),
    )
    write_audit(db, action="PAPER_TRADE_ENTERED", resource=trading_symbol, details={"order_id": order.id, "position_id": pos.id})
    db.commit()

    event_bus.publish(Event(topic="paper.position_opened", payload={"position_id": pos.id, "symbol": trading_symbol, "qty": qty}))
    return {
        "accepted": True,
        "duplicate": False,
        "order_id": order.id,
        "position_id": pos.id,
        "trading_symbol": trading_symbol,
        "strategy_code": strategy_code,
        "sizing": sizing,
        "verification_status": "SIMULATED",
    }


def _close_position(
    db: Session,
    pos: Position,
    exit_price: float,
    exit_reason: str,
    strategy_code: str = "PAPER_AUTO",
    now_utc: datetime | None = None,
) -> Trade:
    now = now_utc or datetime.now(timezone.utc)
    inst = db.query(Instrument).filter(Instrument.id == pos.instrument_id).first()
    exch = inst.exchange if inst else "NSE"
    charges = calculate_option_round_trip_charges(pos.avg_entry_price, exit_price, pos.quantity, exchange=exch)
    gross_pnl = round((exit_price - pos.avg_entry_price) * pos.quantity, 2)
    total_charges = charges["total_all_in_cost"]
    net_pnl = round(gross_pnl - total_charges, 2)

    pos.current_price = exit_price
    pos.unrealized_pnl = 0.0
    pos.status = "CLOSED"
    pos.closed_at = now

    trade = Trade(
        instrument_id=pos.instrument_id,
        mode="PAPER",
        strategy_code=strategy_code,
        trading_symbol=pos.trading_symbol,
        option_type=pos.option_type,
        strike=pos.strike,
        expiry_date=pos.expiry_date,
        quantity=pos.quantity,
        entry_price=pos.avg_entry_price,
        exit_price=exit_price,
        gross_pnl=gross_pnl,
        total_charges=total_charges,
        net_pnl=net_pnl,
        exit_reason=exit_reason,
        verification_status="SIMULATED",
        entry_ts=pos.opened_at,
        exit_ts=now,
    )
    db.add(trade)
    db.flush()

    prev_bal = _latest_balance(db, 25000.0)
    new_bal = round(prev_bal + net_pnl, 2)
    db.add(
        CapitalLedger(
            entry_type="REALIZED_PNL",
            amount=net_pnl,
            balance_after=new_bal,
            mode="PAPER",
            reference_id=f"TRD-{trade.id}",
            description=f"{pos.trading_symbol} exit ({exit_reason}); gross {gross_pnl:+.2f}, costs {total_charges:.2f}.",
            verification_status="SIMULATED",
        )
    )
    write_notification(
        db,
        event_type="PAPER_EXIT",
        severity="INFO" if net_pnl >= 0 else "WARN",
        title=f"PAPER EXIT ({exit_reason}): {pos.trading_symbol}",
        message=f"Exit: {exit_price:.2f} | Gross: INR {gross_pnl:+.2f} | Costs: INR {total_charges:.2f} | Net: INR {net_pnl:+.2f} [SIMULATED]",
    )
    write_audit(db, action="PAPER_TRADE_EXITED", resource=pos.trading_symbol, details={"trade_id": trade.id, "exit_reason": exit_reason, "net_pnl": net_pnl})
    db.commit()

    event_bus.publish(Event(topic="paper.position_closed", payload={"trade_id": trade.id, "net_pnl": net_pnl, "exit_reason": exit_reason}))
    return trade


def process_paper_price_tick(
    db: Session,
    position_id: int,
    ltp: float,
    now_utc: datetime | None = None,
    enable_breakeven_at_1r: bool = True,
) -> dict:
    """Update MTM, move SL to break-even at +1R, trail SL, check target/SL/EOD square-off."""
    now = now_utc or datetime.now(timezone.utc)
    pos = db.query(Position).filter(Position.id == position_id, Position.status == "OPEN", Position.mode == "PAPER").first()
    if not pos:
        return {"action": "NOT_FOUND"}

    pos.current_price = ltp
    pos.unrealized_pnl = round((ltp - pos.avg_entry_price) * pos.quantity, 2)

    # EOD intraday square-off enforcement (15:15 IST default).
    if now.astimezone(IST).time() >= DEFAULT_SQUAREOFF_IST:
        trade = _close_position(db, pos, ltp, "EOD_SQUAREOFF", now_utc=now)
        return {"action": "CLOSED", "exit_reason": "EOD_SQUAREOFF", "trade_id": trade.id, "net_pnl": trade.net_pnl}

    effective_sl = pos.trailing_stop if pos.trailing_stop is not None else pos.stop_loss
    if ltp <= effective_sl:
        trade = _close_position(db, pos, effective_sl, "STOP_LOSS", now_utc=now)
        return {"action": "CLOSED", "exit_reason": "STOP_LOSS", "trade_id": trade.id, "net_pnl": trade.net_pnl}

    if ltp >= pos.target_price:
        trade = _close_position(db, pos, pos.target_price, "TARGET_HIT", now_utc=now)
        return {"action": "CLOSED", "exit_reason": "TARGET_HIT", "trade_id": trade.id, "net_pnl": trade.net_pnl}

    # Adaptive break-even shift after +1R favorable move (never loosens SL).
    initial_risk_pts = pos.avg_entry_price - pos.stop_loss
    updated_sl = False
    if enable_breakeven_at_1r and initial_risk_pts > 0 and ltp >= pos.avg_entry_price + initial_risk_pts:
        if effective_sl < pos.avg_entry_price:
            pos.trailing_stop = round(pos.avg_entry_price, 2)
            updated_sl = True
        else:
            candidate = round(ltp - initial_risk_pts, 2)
            if candidate > effective_sl:
                pos.trailing_stop = candidate
                updated_sl = True

    db.commit()
    return {
        "action": "TRAILING_UPDATED" if updated_sl else "HOLDING",
        "current_price": ltp,
        "effective_sl": pos.trailing_stop,
        "unrealized_pnl": pos.unrealized_pnl,
    }
