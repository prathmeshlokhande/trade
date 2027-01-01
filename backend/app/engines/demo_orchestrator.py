"""Automated Demo / Official Sandbox Trading Orchestrator.

Maintains a strictly SEPARATE `DEMO` virtual ledger (configured `INITIAL_CAPITAL_INR` starting capital)
isolated from live trading and from forced QA test fixtures.
Clearly labels provenance:
- SANDBOX_EXECUTION (real Upstox Sandbox API call)
- SIMULATED_MARKET_DATA
- VERIFIED_LIVE_MARKET_DATA
- HISTORICAL_REPLAY
"""

from datetime import datetime, timezone
import uuid
from sqlalchemy import desc
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.core.config import get_settings
from backend.app.core.constants import DEFAULT_SQUAREOFF_IST, IST
from backend.app.db.models import CapitalLedger, Instrument, Order, Position, Trade
from backend.app.engines.charges import calculate_option_round_trip_charges
from backend.app.engines.oms import can_retry_order, create_idempotent_order, transition_order
from backend.app.engines.signal_validation import validate_trade_setup
from backend.app.engines.upstox_sandbox import DEMO_SANDBOX_EVALUATION, SandboxOrderResponse, UpstoxSandboxClient
from backend.app.services.audit_service import write_audit, write_notification, write_risk_event
from backend.app.services.risk_service import get_risk_config


def _demo_starting_balance() -> float:
    return float(get_settings().initial_capital_inr)


def _ensure_demo_ledger(db: Session) -> float:
    last = db.query(CapitalLedger).filter(CapitalLedger.mode == "DEMO").order_by(desc(CapitalLedger.id)).first()
    if last:
        return round(float(last.balance_after), 2)
    start_bal = _demo_starting_balance()
    entry = CapitalLedger(
        entry_type="INITIAL",
        amount=start_bal,
        balance_after=start_bal,
        mode="DEMO",
        reference_id="DEMO-INIT-001",
        description=f"Isolated Demo / Sandbox starting virtual balance (INR {start_bal:.2f}).",
        verification_status="SANDBOX_EXECUTION",
    )
    try:
        db.add(entry)
        db.commit()
        return start_bal
    except IntegrityError:
        db.rollback()
        existing = db.query(CapitalLedger).filter(CapitalLedger.mode == "DEMO").order_by(desc(CapitalLedger.id)).first()
        if existing:
            return round(float(existing.balance_after), 2)
        raise


def _demo_daily_counters(db: Session, now_utc: datetime) -> tuple[int, float]:
    today = now_utc.astimezone(IST).date()
    trades = db.query(Trade).filter(Trade.mode == "DEMO", Trade.verification_status != "TEST_FIXTURE").all()
    todays = [t for t in trades if t.exit_ts.astimezone(IST).date() == today]
    net_today = sum(float(t.net_pnl) for t in todays)
    return len(todays), round(max(0.0, -net_today), 2)


def get_demo_dashboard(db: Session, sandbox_client: UpstoxSandboxClient | None = None) -> dict:
    sb = sandbox_client or UpstoxSandboxClient()
    current_balance = _ensure_demo_ledger(db)
    open_positions = db.query(Position).filter(Position.mode == "DEMO", Position.status == "OPEN").all()
    invested = round(sum(float(p.deployed_capital) for p in open_positions), 2)
    unrealized = round(sum(float(p.unrealized_pnl) for p in open_positions), 2)
    available = round(max(0.0, current_balance - invested), 2)

    # Exclude forced QA test trades from profitability/strategy reports.
    trades = db.query(Trade).filter(Trade.mode == "DEMO", Trade.verification_status != "TEST_FIXTURE").order_by(desc(Trade.id)).all()
    orders = db.query(Order).filter(Order.mode == "DEMO").order_by(desc(Order.id)).limit(100).all()

    realized = round(sum(float(t.net_pnl) for t in trades), 2)
    charges = round(sum(float(t.total_charges) for t in trades), 2)
    wins = sum(1 for t in trades if t.net_pnl > 0)
    win_rate = round((wins / len(trades)) * 100.0, 2) if trades else None

    # Compute strategy-wise summary & drawdown from demo ledger only.
    strat_map: dict[str, dict] = {}
    for t in trades:
        row = strat_map.setdefault(t.strategy_code, {"trades": 0, "wins": 0, "net_pnl": 0.0, "charges": 0.0})
        row["trades"] += 1
        row["wins"] += 1 if t.net_pnl > 0 else 0
        row["net_pnl"] = round(row["net_pnl"] + t.net_pnl, 2)
        row["charges"] = round(row["charges"] + t.total_charges, 2)

    start_bal = _demo_starting_balance()
    peak = start_bal
    eq = start_bal
    max_dd = 0.0
    for t in sorted(trades, key=lambda x: x.exit_ts):
        eq += t.net_pnl
        peak = max(peak, eq)
        if peak > 0:
            max_dd = max(max_dd, (peak - eq) / peak * 100.0)

    return {
        "sandbox_status": sb.connection_status(),
        "provider_evaluation": DEMO_SANDBOX_EVALUATION,
        "execution_backend": "SANDBOX_EXECUTION" if sb.is_configured() else "PAPER_FALLBACK",
        "market_data_source": "SIMULATED_MARKET_DATA",
        "real_money_trading": False,
        "provenance_labels": [
            "SANDBOX_EXECUTION",
            "SIMULATED_MARKET_DATA",
            "VERIFIED_LIVE_MARKET_DATA",
            "HISTORICAL_REPLAY",
        ],
        "account": {
            "starting_balance": start_bal,
            "updated_capital": current_balance,
            "available_balance": available,
            "invested_amount": invested,
            "realized_pnl": realized,
            "unrealized_pnl": unrealized,
            "trading_charges": charges,
            "net_pnl": round(realized + unrealized, 2),
            "win_rate_pct": win_rate,
            "max_drawdown_pct": round(max_dd, 2) if trades else None,
            "total_trades": len(trades),
        },
        "risk_limits": {
            "max_risk_per_trade_inr": 250.0,
            "max_daily_loss_inr": 500.0,
            "max_trades_per_day": 2,
            "min_net_rr": 2.0,
            "max_simultaneous_positions": 1,
            "options_buying_only": True,
        },
        "active_positions": [
            {
                "id": p.id,
                "trading_symbol": p.trading_symbol,
                "option_type": p.option_type,
                "strike": p.strike,
                "expiry_date": p.expiry_date,
                "quantity": p.quantity,
                "entry_price": p.avg_entry_price,
                "current_price": p.current_price,
                "stop_loss": p.stop_loss,
                "trailing_stop": p.trailing_stop,
                "target_price": p.target_price,
                "deployed_capital": p.deployed_capital,
                "unrealized_pnl": p.unrealized_pnl,
            }
            for p in open_positions
        ],
        "strategy_performance": strat_map,
        "orders": [
            {
                "id": o.id,
                "idempotency_key": o.idempotency_key,
                "trading_symbol": o.trading_symbol,
                "side": o.side,
                "quantity": o.quantity,
                "price": o.price,
                "status": o.status,
                "broker_order_id": o.broker_order_id,
                "data_source": o.data_source,
                "created_at": o.created_at.isoformat(),
            }
            for o in orders
        ],
    }


def execute_demo_order(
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
    instrument_token: str | None = None,
    strategy_code: str = "DEMO_AUTO",
    idempotency_key: str | None = None,
    market_data_source: str = "SIMULATED_MARKET_DATA",
    lot_size_override: int | None = None,
    is_test_fixture: bool = False,
    sandbox_client: UpstoxSandboxClient | None = None,
    now_utc: datetime | None = None,
) -> dict:
    """Validate risk limits and execute through official Upstox Sandbox (or labeled PAPER_FALLBACK)."""
    now = now_utc or datetime.now(timezone.utc)
    if idempotency_key:
        existing_order = db.query(Order).filter(Order.idempotency_key == idempotency_key).first()
        if existing_order:
            return {"accepted": True, "duplicate": True, "order_id": existing_order.id, "status": existing_order.status}

    sb = sandbox_client or UpstoxSandboxClient()
    risk = get_risk_config(db)
    available = _ensure_demo_ledger(db)

    inst = db.query(Instrument).filter(Instrument.symbol == symbol.upper()).first()
    if not inst:
        return {"accepted": False, "decision": "NO TRADE", "rejection_reasons": ["UNKNOWN_INSTRUMENT"]}

    open_count = db.query(Position).filter(Position.mode == "DEMO", Position.status == "OPEN").count()
    trades_today, daily_loss = _demo_daily_counters(db, now)
    eff_lot_size = int(lot_size_override) if (lot_size_override and int(lot_size_override) > 0) else int(inst.lot_size)

    validation = validate_trade_setup(
        mode="PAPER",  # Never LIVE
        data_source=market_data_source,
        is_live_data=market_data_source == "VERIFIED_LIVE_MARKET_DATA",
        kill_switch_active=risk["kill_switch_active"],
        option_type=option_type,
        entry_price=entry_price,
        stop_loss_price=stop_loss_price,
        target_price=target_price,
        bid=bid,
        ask=ask,
        volume=25000,
        open_interest=150000,
        lot_size=eff_lot_size,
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
        signal_score=0.78,
    )
    if not validation["approved"]:
        write_risk_event(
            db,
            "DEMO_ENTRY_REJECTED",
            f"Demo entry blocked ({strategy_code} {trading_symbol if 'trading_symbol' in locals() else symbol} {int(strike)} {option_type}): {', '.join(validation['rejection_reasons'])}",
            details={"strategy_code": strategy_code, "symbol": symbol, "strike": strike, "option_type": option_type, **validation},
        )
        db.commit()
        return {"accepted": False, **validation}

    sizing = validation["sizing"]
    qty = sizing["quantity"]
    trading_symbol = f"{inst.symbol} {expiry_date} {int(strike)} {option_type.upper()}"
    idem = idempotency_key or f"DEMO-{uuid.uuid4().hex[:12].upper()}"
    exec_label = "SANDBOX_EXECUTION" if sb.is_configured() else "PAPER_FALLBACK"

    order, created = create_idempotent_order(
        db,
        idempotency_key=idem,
        instrument_id=inst.id,
        trading_symbol=trading_symbol,
        side="BUY",
        quantity=qty,
        lot_size=eff_lot_size,
        price=entry_price,
        mode="DEMO",
        stop_loss=stop_loss_price,
        target_price=target_price,
        data_source=f"{exec_label}|{market_data_source}",
    )
    if not created:
        return {"accepted": True, "duplicate": True, "order_id": order.id, "status": order.status}

    if sb.is_configured():
        sb_resp: SandboxOrderResponse = sb.place_order(
            instrument_token=instrument_token or f"NSE_FO|{inst.symbol}_{int(strike)}_{option_type.upper()}",
            quantity=qty,
            transaction_type="BUY",
            order_type="LIMIT",
            price=entry_price,
        )
        if sb_resp.status == "UNKNOWN":
            transition_order(db, order, "UNKNOWN")
            db.commit()
            return {"accepted": False, "status": "UNKNOWN", "can_retry": can_retry_order("UNKNOWN"), "order_id": order.id, "error": sb_resp.error}
        if not sb_resp.ok:
            transition_order(db, order, "REJECTED")
            db.commit()
            return {"accepted": False, "status": "REJECTED", "order_id": order.id, "error": sb_resp.error}
        transition_order(db, order, "SUBMITTED", broker_order_id=sb_resp.broker_order_id)
        transition_order(db, order, "FILLED")
    else:
        transition_order(db, order, "SUBMITTED", broker_order_id=f"FALLBACK-{order.id}")
        transition_order(db, order, "FILLED")

    pos = Position(
        instrument_id=inst.id,
        mode="DEMO",
        trading_symbol=trading_symbol,
        option_type=option_type.upper(),
        strike=strike,
        expiry_date=expiry_date,
        quantity=qty,
        lot_size=eff_lot_size,
        strategy_code=strategy_code,
        verification_status=market_data_source,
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
    write_notification(db, "DEMO_ENTRY", f"[{exec_label}] BUY {trading_symbol}", f"Qty: {qty} @ {entry_price:.2f} | SL: {stop_loss_price:.2f} | TP: {target_price:.2f} | Data: {market_data_source}")
    write_audit(db, action="DEMO_ORDER_EXECUTED", resource=trading_symbol, details={"exec_label": exec_label, "strategy": strategy_code, "is_test_fixture": is_test_fixture})
    db.commit()
    db.refresh(pos)
    return {
        "accepted": True,
        "duplicate": False,
        "execution_backend": exec_label,
        "market_data_source": market_data_source,
        "order_id": order.id,
        "broker_order_id": order.broker_order_id,
        "position_id": pos.id,
        "trading_symbol": trading_symbol,
        "sizing": sizing,
    }


def tick_demo_position(
    db: Session,
    position_id: int,
    ltp: float,
    strategy_code: str = "DEMO_AUTO",
    is_test_fixture: bool = False,
    now_utc: datetime | None = None,
) -> dict:
    now = now_utc or datetime.now(timezone.utc)
    pos = db.query(Position).filter(Position.id == position_id, Position.mode == "DEMO", Position.status == "OPEN").first()
    if not pos:
        return {"action": "NOT_FOUND"}

    pos.current_price = ltp
    pos.unrealized_pnl = round((ltp - pos.avg_entry_price) * pos.quantity, 2)

    exit_reason = None
    exit_price = ltp
    eff_sl = pos.trailing_stop if pos.trailing_stop is not None else pos.stop_loss
    if now.astimezone(IST).time() >= DEFAULT_SQUAREOFF_IST:
        exit_reason = "EOD_SQUAREOFF"
    elif ltp <= eff_sl:
        exit_reason, exit_price = "TRAILING_SL" if eff_sl > pos.stop_loss else "STOP_LOSS", eff_sl
    elif ltp >= pos.target_price:
        exit_reason, exit_price = "TARGET_HIT", pos.target_price

    if exit_reason:
        inst = db.query(Instrument).filter(Instrument.id == pos.instrument_id).first()
        exch = inst.exchange if inst else "NSE"
        charges = calculate_option_round_trip_charges(pos.avg_entry_price, exit_price, pos.quantity, exchange=exch, prices_include_spread_slippage=True)
        gross = round((exit_price - pos.avg_entry_price) * pos.quantity, 2)
        net = round(gross - charges["total_all_in_cost"], 2)
        pos.status = "CLOSED"
        pos.current_price = exit_price
        pos.unrealized_pnl = 0.0
        pos.closed_at = now

        ver_status = "TEST_FIXTURE" if is_test_fixture else (pos.verification_status or "SANDBOX_EXECUTION")
        trade = Trade(
            instrument_id=pos.instrument_id,
            mode="DEMO",
            strategy_code=pos.strategy_code or strategy_code,
            trading_symbol=pos.trading_symbol,
            option_type=pos.option_type,
            strike=pos.strike,
            expiry_date=pos.expiry_date,
            quantity=pos.quantity,
            entry_price=pos.avg_entry_price,
            exit_price=exit_price,
            gross_pnl=gross,
            total_charges=charges["total_all_in_cost"],
            net_pnl=net,
            exit_reason=exit_reason,
            verification_status=ver_status,
            entry_ts=pos.opened_at,
            exit_ts=now,
        )
        db.add(trade)
        db.flush()

        prev = _ensure_demo_ledger(db)
        db.add(
            CapitalLedger(
                entry_type="REALIZED_PNL",
                amount=net,
                balance_after=round(prev + net, 2),
                mode="DEMO",
                reference_id=f"DEMO-TRD-{trade.id}",
                description=f"{pos.trading_symbol} demo exit ({exit_reason}).",
                verification_status=ver_status,
            )
        )
        db.commit()
        return {"action": "CLOSED", "exit_reason": exit_reason, "net_pnl": net, "charges": charges["total_all_in_cost"], "trade_id": trade.id}

    risk_pts = pos.avg_entry_price - pos.stop_loss
    updated = False
    if risk_pts > 0 and ltp >= pos.avg_entry_price + risk_pts:
        cand = round(max(pos.avg_entry_price, ltp - risk_pts), 2)
        if cand > eff_sl:
            pos.trailing_stop = cand
            updated = True
    db.commit()
    return {"action": "TRAILING_UPDATED" if updated else "HOLDING", "trailing_stop": pos.trailing_stop, "unrealized_pnl": pos.unrealized_pnl}
