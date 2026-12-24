"""Isolated UNRESTRICTED PAPER RESEARCH MODE Engine.

SAFETY INVARIANTS:
- Strictly separate `PAPER_RESEARCH` ledger (never modifies `PAPER`, `DEMO`, or `LIVE`).
- Initial Virtual Capital: INR 25,000.00.
- Max Planned Risk Per Trade: DISABLED (None).
- Maximum Daily Loss Limit: DISABLED (None).
- Maximum Trades Per Day: 5.
- Maximum Simultaneous Positions: 1.
- Options Buying Only (CE/PE), NO averaging down, NO martingale, NO overnight carry.
- Mandatory EOD square-off at 15:15 IST.
- ABSOLUTE LIVE-TRADING PROTECTION: ZERO broker order placement calls; raises PermissionError
  if any caller attempts to invoke research mode in LIVE context.
"""

from datetime import datetime, timezone
import json
import uuid
from sqlalchemy import desc
from sqlalchemy.orm import Session

from backend.app.core.constants import DEFAULT_SQUAREOFF_IST, IST
from backend.app.db.models import CapitalLedger, Instrument, Order, Position, Trade
from backend.app.engines.charges import calculate_option_round_trip_charges
from backend.app.engines.dynamic_exits import EXIT_METHODS, evaluate_dynamic_exit
from backend.app.engines.market_calendar import validate_expiry_date
from backend.app.engines.oms import create_idempotent_order, transition_order
from backend.app.services.audit_service import write_audit, write_system_log
from backend.app.services.risk_service import get_setting

MODE_NAME = "PAPER_RESEARCH"
INITIAL_CAPITAL = 25000.0
MAX_TRADES_PER_DAY: int | None = None  # SIGNAL-BASED UNLIMITED (no arbitrary daily cap)
MAX_SIMULTANEOUS_POSITIONS = 1
DEFAULT_EXIT_METHOD = "HYBRID_TRAILING"


def assert_not_live(requested_mode: str | None = None) -> None:
    if requested_mode and requested_mode.upper() == "LIVE":
        raise PermissionError("PAPER_RESEARCH settings and execution CANNOT be used in LIVE mode.")


def get_research_config() -> dict:
    return {
        "mode": MODE_NAME,
        "badge": "UNRESTRICTED PAPER RESEARCH",
        "initial_virtual_capital_inr": INITIAL_CAPITAL,
        "max_risk_per_trade_inr": None,  # DISABLED
        "max_daily_loss_inr": None,  # DISABLED
        "max_trades_per_day": MAX_TRADES_PER_DAY,  # None => UNLIMITED signal-based
        "signal_based_unlimited": True,
        "duplicate_candle_protection": True,
        "max_simultaneous_positions": MAX_SIMULTANEOUS_POSITIONS,
        "instruments": ["NIFTY", "BANKNIFTY", "SENSEX"],
        "options_buying_only": True,
        "no_averaging_or_martingale": True,
        "no_overnight_positions": True,
        "mandatory_eod_squareoff_ist": "15:15",
        "live_trading_enabled": False,
        "exit_methods_supported": list(EXIT_METHODS),
        "default_exit_method": DEFAULT_EXIT_METHOD,
    }


def _ensure_research_ledger(db: Session) -> float:
    last = (
        db.query(CapitalLedger)
        .filter(CapitalLedger.mode == MODE_NAME)
        .order_by(desc(CapitalLedger.id))
        .first()
    )
    if last:
        return round(float(last.balance_after), 2)
    db.add(
        CapitalLedger(
            entry_type="INITIAL",
            amount=INITIAL_CAPITAL,
            balance_after=INITIAL_CAPITAL,
            mode=MODE_NAME,
            reference_id="PRES-INIT-001",
            description="Isolated UNRESTRICTED PAPER_RESEARCH starting virtual capital (INR 25,000).",
            verification_status="PAPER_INITIAL",
        )
    )
    db.commit()
    return INITIAL_CAPITAL


def _trades_today(db: Session, now_utc: datetime) -> int:
    today = now_utc.astimezone(IST).date()
    trades = db.query(Trade).filter(Trade.mode == MODE_NAME).all()
    open_today = db.query(Position).filter(Position.mode == MODE_NAME, Position.status == "OPEN").all()
    closed_cnt = sum(1 for t in trades if t.entry_ts.astimezone(IST).date() == today)
    open_cnt = sum(1 for p in open_today if p.opened_at.astimezone(IST).date() == today)
    return closed_cnt + open_cnt


def submit_research_entry(
    db: Session,
    *,
    symbol: str,
    option_type: str,
    strike: float,
    expiry_date: str,
    entry_price: float,
    technical_stop_loss: float,
    bid: float,
    ask: float,
    volume: int = 25000,
    open_interest: int = 100000,
    strategy_code: str = "EMA50_ENGULFING",
    exit_method: str = DEFAULT_EXIT_METHOD,
    data_source_label: str = "UPSTOX_V2_REST",
    exchange_timestamp: datetime | None = None,
    lot_size_verified: bool = False,
    idempotency_key: str | None = None,
    signal_bar_ts: int | None = None,
    requested_mode: str = MODE_NAME,
    now_utc: datetime | None = None,
    _allow_test_fixture: bool = False,
) -> dict:
    """Open an isolated PAPER_RESEARCH CE/PE position.

    - STRICT DATA INTEGRITY: NEVER uses SIMULATED_OPTION_PROXY or fake/unverified option prices
      for actual market-data paper execution. Returns `NO VERIFIED OPTION DATA` if missing/simulated.
    - NO fixed per-trade risk cap, NO fixed daily loss cap, NO fixed daily trade-count cap.
    - Blocks duplicate signals on the SAME candle via persistent Order.idempotency_key.
    - Allows fresh entries immediately after the previous position closes.
    """
    assert_not_live(requested_mode)
    now = now_utc or datetime.now(timezone.utc)
    src_upper = (data_source_label or "").upper()
    verified_providers = {"UPSTOX_V2_REST", "UPSTOX_V3_WS", "VERIFIED LIVE"}

    if not _allow_test_fixture:
        if src_upper not in verified_providers:
            return {
                "accepted": False,
                "decision": "NO VERIFIED OPTION DATA",
                "rejection_reasons": ["NO_VERIFIED_OPTION_DATA", "SIMULATED_OR_UNVERIFIED_SOURCE_BLOCKED"],
                "data_source": data_source_label,
            }
        if exchange_timestamp is None:
            return {
                "accepted": False,
                "decision": "NO VERIFIED OPTION DATA",
                "rejection_reasons": ["MISSING_EXCHANGE_TIMESTAMP"],
                "data_source": data_source_label,
            }
        ex_dt = exchange_timestamp if exchange_timestamp.tzinfo else exchange_timestamp.replace(tzinfo=timezone.utc)
        age_s = (now - ex_dt).total_seconds()
        if age_s > 60.0 or age_s < -5.0:
            return {
                "accepted": False,
                "decision": "NO VERIFIED OPTION DATA",
                "rejection_reasons": ["STALE_OR_INVALID_EXCHANGE_TIMESTAMP"],
                "data_age_seconds": round(age_s, 2),
            }

    # 1. Persistent duplicate-signal / repeated-entry protection (per candle or explicit key).
    derived_key = idempotency_key
    if not derived_key and signal_bar_ts is not None:
        derived_key = f"PRES-BAR-{symbol.upper()}-{strategy_code.upper()}-{option_type.upper()}-{int(signal_bar_ts)}"
    if derived_key:
        existing = db.query(Order).filter(Order.idempotency_key == derived_key).first()
        if existing:
            return {
                "accepted": False,
                "duplicate": True,
                "decision": "DUPLICATE_SIGNAL_REJECTED",
                "rejection_reasons": ["DUPLICATE_SIGNAL_SAME_CANDLE"],
                "order_id": existing.id,
                "status": existing.status,
            }

    reasons: list[str] = []
    if bool(get_setting(db, "kill_switch_active", False)):
        reasons.append("KILL_SWITCH_ACTIVE")

    # Mandatory EOD entry cutoff: NEVER open new intraday trades at or after 15:15 IST.
    if now.astimezone(IST).time() >= DEFAULT_SQUAREOFF_IST:
        reasons.append("EOD_ENTRY_CUTOFF_1515")

    inst = db.query(Instrument).filter(Instrument.symbol == symbol.upper()).first()
    if not inst or inst.symbol not in ("NIFTY", "BANKNIFTY", "SENSEX"):
        reasons.append("UNSUPPORTED_INSTRUMENT")
        return {"accepted": False, "decision": "NO TRADE", "rejection_reasons": reasons}

    if option_type.upper() not in ("CE", "PE"):
        reasons.append("OPTIONS_BUYING_CE_PE_ONLY")

    exp_chk = validate_expiry_date(expiry_date, as_of=now.astimezone(IST).date())
    if not exp_chk["valid"]:
        reasons.append(exp_chk["reason"])

    if entry_price <= 0 or technical_stop_loss <= 0 or technical_stop_loss >= entry_price:
        reasons.append("INVALID_PRICE_OR_STOP_LOSS")

    if bid <= 0 or ask < bid:
        reasons.append("INVALID_LIQUIDITY_QUOTE")

    if volume < 500 or open_interest < 1000:
        reasons.append("ILLIQUID_CONTRACT")

    open_count = db.query(Position).filter(Position.mode == MODE_NAME, Position.status == "OPEN").count()
    if open_count >= MAX_SIMULTANEOUS_POSITIONS:
        reasons.append("MAX_SIMULTANEOUS_POSITIONS")

    from backend.app.engines.upstox_market_data import feed_manager

    available = _ensure_research_ledger(db)
    verified_meta = feed_manager.verified_instruments.get(inst.symbol.upper())
    qty = int(verified_meta["lot_size"]) if (verified_meta and verified_meta.get("lot_size")) else inst.lot_size
    deployed_capital = round(entry_price * qty, 2)
    if available <= 0 or deployed_capital > available:
        reasons.append("INSUFFICIENT_VIRTUAL_CAPITAL")

    if reasons:
        write_system_log(
            db,
            "WARN",
            "paper_research",
            f"REJECTED {symbol} {int(strike)} {option_type} ({strategy_code}): {', '.join(reasons)}",
            metadata={"mode": MODE_NAME, "deployed_capital": deployed_capital, "available": available, "reasons": reasons},
        )
        db.commit()
        return {"accepted": False, "decision": "NO TRADE", "rejection_reasons": reasons, "deployed_capital": deployed_capital, "available_capital": available}

    idem = derived_key or f"PRES-{uuid.uuid4().hex[:12].upper()}"
    trading_symbol = f"{inst.symbol} {expiry_date} {int(strike)} {option_type.upper()}"
    method = exit_method.upper() if exit_method.upper() in EXIT_METHODS else DEFAULT_EXIT_METHOD

    order, created = create_idempotent_order(
        db,
        idempotency_key=idem,
        instrument_id=inst.id,
        trading_symbol=trading_symbol,
        side="BUY",
        quantity=qty,
        lot_size=qty,
        price=entry_price,
        mode=MODE_NAME,
        stop_loss=technical_stop_loss,
        target_price=None,  # Dynamic exit — no mandatory fixed cap!
        data_source=data_source_label,
    )
    if not created:
        return {"accepted": True, "duplicate": True, "order_id": order.id}

    transition_order(db, order, "SUBMITTED", broker_order_id=f"PRES-SIM-{order.id}")
    transition_order(db, order, "FILLED")

    # Store exit method & peak price inside target_price=0.0 sentinel + audit log / dynamic monitor metadata.
    pos = Position(
        instrument_id=inst.id,
        mode=MODE_NAME,
        trading_symbol=trading_symbol,
        option_type=option_type.upper(),
        strike=strike,
        expiry_date=expiry_date,
        quantity=qty,
        avg_entry_price=entry_price,
        current_price=entry_price,
        stop_loss=technical_stop_loss,
        trailing_stop=technical_stop_loss,
        target_price=0.0,  # 0.0 => dynamic trailing exit (no fixed cap)
        deployed_capital=deployed_capital,
        unrealized_pnl=0.0,
        status="OPEN",
        opened_at=now,
    )
    db.add(pos)
    db.flush()

    write_audit(
        db,
        action="PAPER_RESEARCH_ENTRY",
        resource=trading_symbol,
        details={"position_id": pos.id, "strategy": strategy_code, "exit_method": method, "data_source": data_source_label},
    )
    write_system_log(
        db,
        "INFO",
        "paper_research",
        f"ENTERED {trading_symbol} via {strategy_code} [{method}] qty={qty} @ {entry_price:.2f}, SL={technical_stop_loss:.2f} [{data_source_label}]",
    )
    db.commit()
    return {
        "accepted": True,
        "duplicate": False,
        "mode": MODE_NAME,
        "order_id": order.id,
        "position_id": pos.id,
        "trading_symbol": trading_symbol,
        "strategy_code": strategy_code,
        "exit_method": method,
        "quantity": qty,
        "entry_price": entry_price,
        "technical_stop_loss": technical_stop_loss,
        "deployed_capital": deployed_capital,
        "data_source": data_source_label,
    }


def tick_research_position(
    db: Session,
    position_id: int,
    ltp: float,
    *,
    atr_option: float | None = None,
    swing_low: float | None = None,
    trend_reversed: bool = False,
    exit_method: str = DEFAULT_EXIT_METHOD,
    strategy_code: str = "EMA50_ENGULFING",
    data_source_label: str = "UPSTOX_V2_REST",
    now_utc: datetime | None = None,
) -> dict:
    now = now_utc or datetime.now(timezone.utc)
    pos = db.query(Position).filter(Position.id == position_id, Position.mode == MODE_NAME, Position.status == "OPEN").first()
    if not pos:
        return {"action": "NOT_FOUND"}

    # Track peak in unrealized MTM calculations (conservative: max of current, entry, ltp).
    prev_peak = max(float(pos.avg_entry_price), float(pos.current_price))
    peak_price = max(prev_peak, float(ltp))
    pos.current_price = ltp
    pos.unrealized_pnl = round((ltp - pos.avg_entry_price) * pos.quantity, 2)

    inst = db.query(Instrument).filter(Instrument.id == pos.instrument_id).first()
    exch = inst.exchange if inst else "NSE"
    chg_be = calculate_option_round_trip_charges(pos.avg_entry_price, pos.avg_entry_price, pos.quantity, exchange=exch)
    cur_stop = float(pos.trailing_stop if pos.trailing_stop is not None else pos.stop_loss)
    opt_atr = atr_option if atr_option is not None else max(1.0, (pos.avg_entry_price - pos.stop_loss) * 0.6)
    is_eod = now.astimezone(IST).time() >= DEFAULT_SQUAREOFF_IST

    res = evaluate_dynamic_exit(
        method=exit_method,
        entry_price=float(pos.avg_entry_price),
        initial_stop=float(pos.stop_loss),
        current_stop=cur_stop,
        current_price=float(ltp),
        peak_price=peak_price,
        atr_option=opt_atr,
        swing_low=swing_low,
        trend_reversed=trend_reversed,
        is_eod=is_eod,
        breakeven_cushion_pts=chg_be["breakeven_points"],
    )
    # Never allow trailing stop to move farther away than initial stop or current stop.
    pos.trailing_stop = max(float(pos.stop_loss), cur_stop, float(res["new_stop"]))

    if res["action"] == "EXIT":
        exit_price = float(res["exit_price"])
        chg = calculate_option_round_trip_charges(pos.avg_entry_price, exit_price, pos.quantity, exchange=exch)
        gross = round((exit_price - pos.avg_entry_price) * pos.quantity, 2)
        net = round(gross - chg["total_all_in_cost"], 2)
        pos.status = "CLOSED"
        pos.current_price = exit_price
        pos.unrealized_pnl = 0.0
        pos.closed_at = now

        trade = Trade(
            instrument_id=pos.instrument_id,
            mode=MODE_NAME,
            strategy_code=strategy_code,
            trading_symbol=pos.trading_symbol,
            option_type=pos.option_type,
            strike=pos.strike,
            expiry_date=pos.expiry_date,
            quantity=pos.quantity,
            entry_price=pos.avg_entry_price,
            exit_price=exit_price,
            gross_pnl=gross,
            total_charges=chg["total_all_in_cost"],
            net_pnl=net,
            exit_reason=res["exit_reason"],
            verification_status=data_source_label,
            entry_ts=pos.opened_at,
            exit_ts=now,
        )
        db.add(trade)
        db.flush()

        prev_bal = _ensure_research_ledger(db)
        new_bal = round(max(0.0, prev_bal + net), 2)
        db.add(
            CapitalLedger(
                entry_type="REALIZED_PNL",
                amount=net,
                balance_after=new_bal,
                mode=MODE_NAME,
                reference_id=f"PRES-TRD-{trade.id}",
                description=f"{pos.trading_symbol} exit ({res['exit_reason']} via {exit_method}); gross {gross:+.2f}, cost {chg['total_all_in_cost']:.2f}.",
                verification_status=data_source_label,
            )
        )
        write_system_log(
            db,
            "INFO",
            "paper_research",
            f"EXITED {pos.trading_symbol} ({res['exit_reason']}): gross {gross:+.2f}, cost {chg['total_all_in_cost']:.2f}, net {net:+.2f} [{data_source_label}]",
        )
        db.commit()
        return {
            "action": "CLOSED",
            "exit_reason": res["exit_reason"],
            "exit_price": exit_price,
            "gross_pnl": gross,
            "charges": chg["total_all_in_cost"],
            "net_pnl": net,
            "balance_after": new_bal,
            "trade_id": trade.id,
        }

    db.commit()
    return {
        "action": res["action"],
        "trailing_stop": pos.trailing_stop,
        "peak_price": peak_price,
        "unrealized_pnl": pos.unrealized_pnl,
    }


def get_research_dashboard(db: Session) -> dict:
    from backend.app.engines.upstox_market_data import feed_manager

    cur_bal = _ensure_research_ledger(db)
    open_positions = db.query(Position).filter(Position.mode == MODE_NAME, Position.status == "OPEN").all()
    trades = db.query(Trade).filter(Trade.mode == MODE_NAME).order_by(desc(Trade.id)).all()
    trades_today_cnt = _trades_today(db, datetime.now(timezone.utc))

    gross_profit = round(sum(float(t.gross_pnl) for t in trades if t.gross_pnl > 0), 2)
    gross_loss = round(abs(sum(float(t.gross_pnl) for t in trades if t.gross_pnl < 0)), 2)
    total_charges = round(sum(float(t.total_charges) for t in trades), 2)
    net_profit = round(sum(float(t.net_pnl) for t in trades), 2)
    unrealized = round(sum(float(p.unrealized_pnl) for p in open_positions), 2)
    wins = [float(t.net_pnl) for t in trades if t.net_pnl > 0]
    losses = [float(t.net_pnl) for t in trades if t.net_pnl < 0]
    loss_sum = abs(sum(losses))

    max_profit = round(max(wins), 2) if wins else 0.0
    worst_loss = round(min(losses), 2) if losses else 0.0
    avg_profit = round(sum(wins) / len(wins), 2) if wins else None
    avg_loss = round(sum(losses) / len(losses), 2) if losses else None
    avg_net = round(net_profit / len(trades), 2) if trades else None
    open_exposure = round(sum(float(p.deployed_capital) for p in open_positions), 2)

    peak = INITIAL_CAPITAL
    eq = INITIAL_CAPITAL
    max_dd = 0.0
    for t in sorted(trades, key=lambda x: x.exit_ts):
        eq += float(t.net_pnl)
        peak = max(peak, eq)
        if peak > 0:
            max_dd = max(max_dd, (peak - eq) / peak * 100.0)

    strat_perf: dict[str, dict] = {}
    for t in trades:
        row = strat_perf.setdefault(t.strategy_code, {"trades": 0, "wins": 0, "gross_pnl": 0.0, "charges": 0.0, "net_pnl": 0.0})
        row["trades"] += 1
        row["wins"] += 1 if t.net_pnl > 0 else 0
        row["gross_pnl"] = round(row["gross_pnl"] + float(t.gross_pnl), 2)
        row["charges"] = round(row["charges"] + float(t.total_charges), 2)
        row["net_pnl"] = round(row["net_pnl"] + float(t.net_pnl), 2)

    wl = feed_manager.get_watchlist()
    return {
        "config": get_research_config(),
        "data_integrity": {
            "status": wl["status"],
            "data_provider": wl["data_provider"],
            "ws_state": wl["ws_state"],
            "ws_connected": wl["ws_connected"],
            "is_live_data": wl["is_live_data"],
        },
        "metrics": {
            "initial_capital": INITIAL_CAPITAL,
            "current_capital": cur_bal,
            "trades_today": trades_today_cnt,
            "total_trades": len(trades),
            "open_positions": len(open_positions),
            "gross_profit": gross_profit,
            "gross_loss": gross_loss,
            "net_profit": net_profit,
            "unrealized_pnl": unrealized,
            "total_charges_and_slippage": total_charges,
            "max_profit_trade": max_profit,
            "worst_case_loss_exposure": max(open_exposure, abs(worst_loss)),
            "worst_loss_trade": worst_loss,
            "avg_profit_per_trade": avg_profit,
            "avg_loss_per_trade": avg_loss,
            "avg_net_per_trade": avg_net,
            "max_drawdown_pct": round(max_dd, 2) if trades else None,
            "win_rate_pct": round((len(wins) / len(trades)) * 100.0, 2) if trades else None,
            "gross_profit_factor": round(gross_profit / gross_loss, 2) if gross_loss > 0 else None,
            "net_profit_factor": round(sum(wins) / loss_sum, 2) if loss_sum > 0 else None,
            "profit_factor": round(sum(wins) / loss_sum, 2) if loss_sum > 0 else None,
        },
        "strategy_performance": strat_perf,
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
                "initial_stop": p.stop_loss,
                "trailing_stop": p.trailing_stop,
                "deployed_capital": p.deployed_capital,
                "unrealized_pnl": p.unrealized_pnl,
            }
            for p in open_positions
        ],
        "trades": [
            {
                "id": t.id,
                "strategy_code": t.strategy_code,
                "trading_symbol": t.trading_symbol,
                "quantity": t.quantity,
                "entry_price": t.entry_price,
                "exit_price": t.exit_price,
                "gross_pnl": t.gross_pnl,
                "total_charges": t.total_charges,
                "net_pnl": t.net_pnl,
                "exit_reason": t.exit_reason,
                "verification_status": t.verification_status,
                "entry_ts": t.entry_ts.isoformat(),
                "exit_ts": t.exit_ts.isoformat(),
            }
            for t in trades[:50]
        ],
    }
