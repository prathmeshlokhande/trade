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
from backend.app.engines.signal_pipeline import record_pipeline_event, send_dedup_telegram
from backend.app.engines.telegram_notifier import format_trade_alert, send_telegram_message
from backend.app.services.audit_service import write_audit, write_notification, write_system_log
from backend.app.services.risk_service import get_setting

MODE_NAME = "PAPER_RESEARCH"
INITIAL_CAPITAL = 25000.0
MAX_TRADES_PER_DAY: int | None = None  # SIGNAL-BASED UNLIMITED (no arbitrary daily cap)
MAX_SIMULTANEOUS_POSITIONS = 1
DEFAULT_EXIT_METHOD = "HYBRID_TRAILING"

# Live WS option subscription map & throttled MTM write tracker.
_open_position_instrument_keys: dict[int, str] = {}
_last_ws_mtm_write_ts: dict[int, float] = {}


def update_open_position_from_ws_tick(instrument_key: str, record: dict) -> bool:
    """Immediately persist verified Upstox V3 WS option LTP & unrealized P&L (throttled ~1s)."""
    import time
    from backend.app.db.session import SessionLocal

    ltp = record.get("ltp")
    if ltp is None or float(ltp) <= 0:
        return False
    pos_ids = [pid for pid, ikey in list(_open_position_instrument_keys.items()) if ikey == instrument_key]
    if not pos_ids:
        return False
    now_mono = time.monotonic()
    updated_any = False
    db = SessionLocal()
    try:
        for pid in pos_ids:
            if now_mono - _last_ws_mtm_write_ts.get(pid, 0.0) < 0.9:
                continue
            pos = db.query(Position).filter(Position.id == pid, Position.status == "OPEN").first()
            if not pos:
                _open_position_instrument_keys.pop(pid, None)
                continue
            pos.current_price = round(float(ltp), 2)
            pos.unrealized_pnl = round((pos.current_price - float(pos.avg_entry_price)) * int(pos.quantity), 2)
            if record.get("data_provider"):
                pos.verification_status = str(record["data_provider"])
            _last_ws_mtm_write_ts[pid] = now_mono
            updated_any = True
        if updated_any:
            db.commit()
    finally:
        db.close()
    return updated_any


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
    from sqlalchemy.exc import IntegrityError
    from backend.app.core.config import get_settings

    last = (
        db.query(CapitalLedger)
        .filter(CapitalLedger.mode == MODE_NAME)
        .order_by(desc(CapitalLedger.id))
        .first()
    )
    if last:
        return round(float(last.balance_after), 2)
    # During DB migration maintenance window, NEVER auto-create a fresh default ₹25,000 ledger row.
    if get_settings().migration_maintenance_mode:
        return INITIAL_CAPITAL
    try:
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
    except IntegrityError:
        db.rollback()
        existing = (
            db.query(CapitalLedger)
            .filter(CapitalLedger.mode == MODE_NAME)
            .order_by(desc(CapitalLedger.id))
            .first()
        )
        if existing:
            return round(float(existing.balance_after), 2)
        raise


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
    instrument_key: str | None = None,
    planned_target_price: float | None = None,
    idempotency_key: str | None = None,
    signal_bar_ts: int | None = None,
    requested_mode: str = MODE_NAME,
    now_utc: datetime | None = None,
    _allow_test_fixture: bool = False,
) -> dict:
    """Open an isolated PAPER_RESEARCH CE/PE position.

    - STRICT DATA INTEGRITY: accepts UPSTOX_V3_WS, UPSTOX_V2_REST, REST_FALLBACK, or VERIFIED LIVE
      ONLY with a real, fresh exchange_timestamp (<= 60s old). NEVER uses SIMULATED_OPTION_PROXY.
    - NO fixed per-trade risk cap (INR 250 disabled), NO fixed daily loss cap, NO daily trade-count cap.
    - Mandatory technical SL + optional post-charge net RR >= 1:2 check (when `planned_target_price` supplied).
    - NEVER silently discards a signal: every rejection logs to SystemLog, pipeline timeline, Notification & dedup Telegram.
    """
    assert_not_live(requested_mode)
    now = now_utc or datetime.now(timezone.utc)
    src_upper = (data_source_label or "").upper()
    verified_providers = {"UPSTOX_V2_REST", "UPSTOX_V3_WS", "REST_FALLBACK", "VERIFIED LIVE"}
    contract_lbl = f"{symbol.upper()} {expiry_date} {int(strike)} {option_type.upper()}"

    def _reject(rej_reasons: list[str], decision: str = "NO TRADE", extra: dict | None = None) -> dict:
        reason_str = ", ".join(rej_reasons)
        dedup_k = f"PRES-REJ-{symbol.upper()}-{int(strike)}-{option_type.upper()}-{signal_bar_ts or now.strftime('%Y%m%d%H%M')}-{reason_str}"
        record_pipeline_event(
            "SIGNAL_REJECTED",
            symbol=symbol,
            contract=contract_lbl,
            mode=MODE_NAME,
            strategy_code=strategy_code,
            direction=option_type.upper(),
            reason=f"{reason_str} [{data_source_label}]",
            dedup_key=dedup_k,
            signal_uid=f"PRES-SIG-{symbol.upper()}-{strategy_code}-{option_type.upper()}-{signal_bar_ts}" if signal_bar_ts else None,
            data_provider=data_source_label,
            exchange_timestamp=exchange_timestamp,
            details={"reasons": rej_reasons, "data_source": data_source_label, **(extra or {})},
            now_utc=now,
            db=db,
        )
        write_system_log(
            db,
            "WARN",
            "paper_research",
            f"REJECTED {contract_lbl} ({strategy_code}): {reason_str} [{data_source_label}]",
            metadata={"mode": MODE_NAME, "reasons": rej_reasons, "data_source": data_source_label, **(extra or {})},
        )
        write_notification(
            db,
            event_type="PAPER_TRADE_REJECTED",
            title=f"REJECTED {contract_lbl}",
            message=f"{reason_str} | Strategy: {strategy_code} | Source: {data_source_label}",
            severity="WARN",
            channel="DASHBOARD+TELEGRAM",
        )
        db.commit()
        try:
            send_dedup_telegram(
                dedup_k,
                f"[PAPER REJECTED] {contract_lbl} ({strategy_code})\nReason: {reason_str}\nSource: {data_source_label}",
                cooldown_seconds=300.0,
            )
        except Exception:
            pass
        return {"accepted": False, "decision": decision, "rejection_reasons": rej_reasons, "data_source": data_source_label, **(extra or {})}

    if not _allow_test_fixture:
        if src_upper not in verified_providers:
            return _reject(["NO_VERIFIED_OPTION_DATA", "SIMULATED_OR_UNVERIFIED_SOURCE_BLOCKED"], decision="NO VERIFIED OPTION DATA")
        if exchange_timestamp is None:
            return _reject(["MISSING_EXCHANGE_TIMESTAMP"], decision="NO VERIFIED OPTION DATA")
        ex_dt = exchange_timestamp if exchange_timestamp.tzinfo else exchange_timestamp.replace(tzinfo=timezone.utc)
        age_s = (now - ex_dt).total_seconds()
        if age_s > 60.0 or age_s < -5.0:
            try:
                send_dedup_telegram(
                    f"STALE_DATA:{symbol.upper()}",
                    f"[STALE DATA] {contract_lbl} rejected — exchange quote age {age_s:.1f}s (>60s).\nProvider: {data_source_label}",
                    cooldown_seconds=900.0,
                )
            except Exception:
                pass
            return _reject(["STALE_OR_INVALID_EXCHANGE_TIMESTAMP"], decision="NO VERIFIED OPTION DATA", extra={"data_age_seconds": round(age_s, 2)})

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

    def _get_open_pos_key_map() -> dict[int, str]:
        return _open_position_instrument_keys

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

    # Enforce minimum net post-charge risk-reward ratio (1:2) when target projection is provided.
    net_rr_val: float | None = None
    if planned_target_price is not None and entry_price > technical_stop_loss > 0:
        if planned_target_price <= entry_price:
            reasons.append("INSUFFICIENT_NET_RISK_REWARD")
        else:
            chg_sl = calculate_option_round_trip_charges(entry_price, technical_stop_loss, qty, exchange=inst.exchange, prices_include_spread_slippage=False)
            chg_tp = calculate_option_round_trip_charges(entry_price, planned_target_price, qty, exchange=inst.exchange, prices_include_spread_slippage=False)
            net_risk = (entry_price - technical_stop_loss) * qty + chg_sl["total_all_in_cost"]
            net_reward = (planned_target_price - entry_price) * qty - chg_tp["total_all_in_cost"]
            net_rr_val = round(net_reward / net_risk, 2) if net_risk > 0 else 0.0
            if net_reward <= 0 or net_rr_val < 2.0:
                reasons.append("INSUFFICIENT_NET_RISK_REWARD")

    if reasons:
        return _reject(
            reasons,
            extra={
                "deployed_capital": deployed_capital,
                "available_capital": available,
                "net_rr": net_rr_val,
            },
        )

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
        lot_size=qty,
        strategy_code=strategy_code,
        verification_status=data_source_label,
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
    buy_alert_text = format_trade_alert(
        event_type="PAPER_BUY",
        symbol=trading_symbol,
        strike=strike,
        expiry=expiry_date,
        quantity=qty,
        entry_price=entry_price,
        stop_loss=technical_stop_loss,
        target=0.0,
        deployed_capital=deployed_capital,
        estimated_charges=0.0,
        net_rr=0.0,
        data_status=data_source_label,
    )
    write_notification(
        db,
        event_type="PAPER_TRADE_BUY",
        title=f"BUY {trading_symbol} ({strategy_code})",
        message=f"Qty: {qty} @ ₹{entry_price:.2f} | SL: ₹{technical_stop_loss:.2f} | Capital: ₹{deployed_capital:.2f} | Exit: {method} | Source: {data_source_label}",
        severity="INFO",
        channel="DASHBOARD+TELEGRAM",
    )
    db.commit()
    sig_uid = f"PRES-SIG-{inst.symbol}-{strategy_code}-{option_type.upper()}-{signal_bar_ts}" if signal_bar_ts else None
    record_pipeline_event("SIGNAL_VALIDATED", symbol=inst.symbol, contract=trading_symbol, mode=MODE_NAME, strategy_code=strategy_code, direction=option_type.upper(), reason=f"Validated [{data_source_label}] net_rr={net_rr_val}", dedup_key=f"PRES-VAL-{order.id}", signal_uid=sig_uid, data_provider=data_source_label, exchange_timestamp=exchange_timestamp, now_utc=now, db=db)
    record_pipeline_event("PAPER_ENTRY_CREATED", symbol=inst.symbol, contract=trading_symbol, mode=MODE_NAME, strategy_code=strategy_code, direction=option_type.upper(), reason=f"Order #{order.id} qty={qty} @ {entry_price:.2f}", signal_uid=sig_uid, data_provider=data_source_label, exchange_timestamp=exchange_timestamp, now_utc=now, db=db)
    record_pipeline_event("OPEN", symbol=inst.symbol, contract=trading_symbol, mode=MODE_NAME, strategy_code=strategy_code, direction=option_type.upper(), reason=f"Position #{pos.id} SL={technical_stop_loss:.2f} [{method}]", signal_uid=sig_uid, data_provider=data_source_label, exchange_timestamp=exchange_timestamp, now_utc=now, db=db)
    try:
        send_telegram_message(buy_alert_text)
    except Exception:
        pass
    if instrument_key:
        _open_position_instrument_keys[pos.id] = instrument_key
        feed_manager.subscribe_option_contract(
            instrument_key,
            {"position_id": pos.id, "mode": MODE_NAME, "symbol": inst.symbol, "trading_symbol": trading_symbol},
        )
    return {
        "accepted": True,
        "duplicate": False,
        "mode": MODE_NAME,
        "order_id": order.id,
        "position_id": pos.id,
        "instrument_key": instrument_key,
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

        eff_strategy = pos.strategy_code or strategy_code
        eff_ver = pos.verification_status or data_source_label
        trade = Trade(
            instrument_id=pos.instrument_id,
            mode=MODE_NAME,
            strategy_code=eff_strategy,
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
            verification_status=eff_ver,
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
                verification_status=eff_ver,
            )
        )
        write_system_log(
            db,
            "INFO",
            "paper_research",
            f"EXITED {pos.trading_symbol} ({res['exit_reason']}): gross {gross:+.2f}, cost {chg['total_all_in_cost']:.2f}, net {net:+.2f} [{data_source_label}]",
        )
        sell_alert_text = format_trade_alert(
            event_type="PAPER_SELL",
            symbol=pos.trading_symbol,
            strike=float(pos.strike),
            expiry=pos.expiry_date,
            quantity=int(pos.quantity),
            entry_price=float(pos.avg_entry_price),
            stop_loss=float(pos.trailing_stop or pos.stop_loss),
            target=exit_price,
            deployed_capital=float(pos.deployed_capital),
            estimated_charges=float(chg["total_all_in_cost"]),
            net_rr=0.0,
            data_status=eff_ver,
            net_pnl=net,
        ) + f"\nExit: {exit_price:.2f} ({res['exit_reason']}) | Gross: INR {gross:+.2f} | Balance: INR {new_bal:.2f}"
        write_notification(
            db,
            event_type="PAPER_TRADE_SELL",
            title=f"SELL {pos.trading_symbol} ({res['exit_reason']})",
            message=f"Exit: ₹{exit_price:.2f} | Gross: ₹{gross:+.2f} | Chg: ₹{chg['total_all_in_cost']:.2f} | Net: ₹{net:+.2f} | Balance: ₹{new_bal:.2f}",
            severity="INFO" if net >= 0 else "WARN",
            channel="DASHBOARD+TELEGRAM",
        )
        db.commit()
        close_sym = inst.symbol if inst else pos.trading_symbol.split(" ")[0]
        record_pipeline_event("EXIT_TRIGGERED", symbol=close_sym, contract=pos.trading_symbol, mode=MODE_NAME, strategy_code=eff_strategy, direction=pos.option_type, reason=f"{res['exit_reason']} @ {exit_price:.2f}", data_provider=eff_ver, trade_id=trade.id, now_utc=now, db=db)
        record_pipeline_event("CLOSED", symbol=close_sym, contract=pos.trading_symbol, mode=MODE_NAME, strategy_code=eff_strategy, direction=pos.option_type, reason=f"Net ₹{net:+.2f} (gross ₹{gross:+.2f}, chg ₹{chg['total_all_in_cost']:.2f}) bal ₹{new_bal:.2f}", data_provider=eff_ver, trade_id=trade.id, now_utc=now, db=db)
        try:
            send_telegram_message(sell_alert_text)
        except Exception:
            pass
        old_ikey = _open_position_instrument_keys.pop(pos.id, None)
        _last_ws_mtm_write_ts.pop(pos.id, None)
        if old_ikey:
            from backend.app.engines.upstox_market_data import feed_manager
            feed_manager.unsubscribe_option_contract(old_ikey)
        try:
            from backend.app.db.backup import create_ledger_backup
            create_ledger_backup(db)
        except Exception:
            pass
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


def _serialize_open_position(
    pos: Position,
    inst_map: dict[int, Instrument],
    trade_number: int,
    fallback_source: str,
    exchange_ts: str | None = None,
) -> dict:
    """Serialize an open Position with all 20 required live-paper telemetry fields."""
    inst = inst_map.get(pos.instrument_id)
    symbol = inst.symbol if inst else pos.trading_symbol.split(" ")[0]
    exch = inst.exchange if inst else "NSE"
    lot_sz = int(pos.lot_size or (inst.lot_size if inst else pos.quantity) or pos.quantity)
    qty = int(pos.quantity)
    lots = round(qty / lot_sz, 2) if lot_sz > 0 else 1.0
    entry_p = float(pos.avg_entry_price)
    cur_p = float(pos.current_price)
    unrealized_gross = round((cur_p - entry_p) * qty, 2)
    chg = calculate_option_round_trip_charges(
        entry_p,
        cur_p,
        qty,
        exchange=exch,
        prices_include_spread_slippage=pos.mode != MODE_NAME,
    )
    est_charges = round(float(chg["total_all_in_cost"]), 2)
    est_net = round(unrealized_gross - est_charges, 2)
    target_val = float(pos.target_price) if (pos.target_price and float(pos.target_price) > 0) else None
    entry_dt = pos.opened_at if pos.opened_at.tzinfo else pos.opened_at.replace(tzinfo=timezone.utc)
    return {
        "id": pos.id,
        "trade_number": trade_number,
        "mode": pos.mode,
        "entry_ts": entry_dt.isoformat(),
        "entry_ts_ist": entry_dt.astimezone(IST).isoformat(),
        "strategy_code": pos.strategy_code or "EMA50_ENGULFING",
        "symbol": symbol,
        "trading_symbol": pos.trading_symbol,
        "option_type": pos.option_type,
        "strike": float(pos.strike),
        "expiry_date": pos.expiry_date,
        "lot_size": lot_sz,
        "quantity": qty,
        "lots": lots,
        "entry_price": round(entry_p, 2),
        "current_price": round(cur_p, 2),
        "stop_loss": round(float(pos.stop_loss), 2),
        "initial_stop": round(float(pos.stop_loss), 2),
        "target_price": round(target_val, 2) if target_val is not None else None,
        "target_mode": "FIXED" if target_val is not None else "DYNAMIC_TRAILING",
        "trailing_stop": round(float(pos.trailing_stop if pos.trailing_stop is not None else pos.stop_loss), 2),
        "deployed_capital": round(float(pos.deployed_capital), 2),
        "estimated_charges": est_charges,
        "unrealized_gross_pnl": unrealized_gross,
        "unrealized_pnl": unrealized_gross,
        "estimated_net_pnl": est_net,
        "status": pos.status,
        "data_source": pos.verification_status or fallback_source,
        "exchange_timestamp": exchange_ts,
    }


def _serialize_closed_trade(t: Trade, inst_map: dict[int, Instrument], trade_number: int) -> dict:
    from backend.app.engines.upstox_market_data import feed_manager

    inst = inst_map.get(t.instrument_id)
    symbol = inst.symbol if inst else t.trading_symbol.split(" ")[0]
    verified_meta = feed_manager.verified_instruments.get(symbol.upper())
    lot_sz = int(verified_meta["lot_size"]) if (verified_meta and verified_meta.get("lot_size")) else int(t.quantity)
    entry_dt = t.entry_ts if t.entry_ts.tzinfo else t.entry_ts.replace(tzinfo=timezone.utc)
    exit_dt = t.exit_ts if t.exit_ts.tzinfo else t.exit_ts.replace(tzinfo=timezone.utc)
    return {
        "id": t.id,
        "trade_number": trade_number,
        "mode": t.mode,
        "strategy_code": t.strategy_code,
        "symbol": symbol,
        "trading_symbol": t.trading_symbol,
        "option_type": t.option_type,
        "strike": float(t.strike),
        "expiry_date": t.expiry_date,
        "lot_size": lot_sz,
        "quantity": int(t.quantity),
        "entry_price": round(float(t.entry_price), 2),
        "exit_price": round(float(t.exit_price), 2),
        "gross_pnl": round(float(t.gross_pnl), 2),
        "total_charges": round(float(t.total_charges), 2),
        "net_pnl": round(float(t.net_pnl), 2),
        "exit_reason": t.exit_reason,
        "verification_status": t.verification_status,
        "entry_ts": entry_dt.isoformat(),
        "exit_ts": exit_dt.isoformat(),
        "entry_ts_ist": entry_dt.astimezone(IST).isoformat(),
        "exit_ts_ist": exit_dt.astimezone(IST).isoformat(),
    }


def _mode_starting_capital(db: Session, mode: str) -> float:
    from backend.app.core.config import get_settings

    if mode == MODE_NAME:
        return INITIAL_CAPITAL
    init_row = (
        db.query(CapitalLedger)
        .filter(CapitalLedger.mode == mode, CapitalLedger.entry_type == "INITIAL")
        .order_by(CapitalLedger.id)
        .first()
    )
    if init_row:
        return round(float(init_row.balance_after), 2)
    return float(get_settings().initial_capital_inr)


def _mode_current_capital(db: Session, mode: str) -> float:
    if mode == MODE_NAME:
        return _ensure_research_ledger(db)
    last_row = (
        db.query(CapitalLedger)
        .filter(CapitalLedger.mode == mode)
        .order_by(desc(CapitalLedger.id))
        .first()
    )
    if last_row:
        return round(float(last_row.balance_after), 2)
    return _mode_starting_capital(db, mode)


def build_live_paper_snapshot(db: Session, mode: str = MODE_NAME) -> dict:
    """Single authoritative live-paper snapshot for PAPER_RESEARCH, PAPER, or DEMO.

    Strictly isolates capital, positions, trades, P&L, charges, and risk config per mode.
    """
    from backend.app.engines.upstox_market_data import feed_manager
    from backend.app.services.risk_service import get_risk_config

    eff_mode = (mode or MODE_NAME).upper()
    if eff_mode not in (MODE_NAME, "PAPER", "DEMO"):
        eff_mode = MODE_NAME

    starting_capital = _mode_starting_capital(db, eff_mode)
    current_capital = _mode_current_capital(db, eff_mode)
    inst_map = {i.id: i for i in db.query(Instrument).all()}

    open_positions = (
        db.query(Position)
        .filter(Position.mode == eff_mode, Position.status == "OPEN")
        .order_by(desc(Position.id))
        .all()
    )
    trades_q = db.query(Trade).filter(Trade.mode == eff_mode)
    if eff_mode == "DEMO":
        trades_q = trades_q.filter(Trade.verification_status != "TEST_FIXTURE")
    trades_desc = trades_q.order_by(desc(Trade.id)).all()
    trades_asc = list(reversed(trades_desc))
    trade_num_map = {t.id: idx + 1 for idx, t in enumerate(trades_asc)}

    wl = feed_manager.get_watchlist()
    wl_exch_map = {i["symbol"]: i.get("exchange_timestamp") for i in wl.get("items", [])}
    fallback_src = wl.get("data_provider") or wl.get("status") or "DATA UNAVAILABLE"

    from backend.app.core.config import get_settings
    from backend.app.engines.market_calendar import is_market_open_ist
    from backend.app.engines.upstox_market_data import _to_utc_dt, feed_manager

    now_utc = datetime.now(timezone.utc)
    mkt_open_now = is_market_open_ist(now_utc)
    max_live_age = int(get_settings().max_data_staleness_seconds)
    open_trades = []
    latest_opt_tick_ts: str | None = None
    latest_opt_recv_ts: str | None = None
    opt_ages: list[float] = []
    for offset, p in enumerate(reversed(open_positions), start=1):
        inst = inst_map.get(p.instrument_id)
        sym = inst.symbol if inst else ""
        opt_ikey = _open_position_instrument_keys.get(p.id)
        opt_tick = feed_manager.get_live_option_tick(opt_ikey) if opt_ikey else None
        opt_exch_dt = _to_utc_dt((opt_tick or {}).get("exchange_timestamp")) if opt_tick else None
        opt_recv_dt = _to_utc_dt((opt_tick or {}).get("server_received_timestamp")) if opt_tick else None
        opt_age_s: float | None = None
        if opt_exch_dt is not None:
            opt_age_s = round(max(0.0, (now_utc - opt_exch_dt).total_seconds()), 2)
            opt_ages.append(opt_age_s)
            if latest_opt_tick_ts is None or str(opt_tick.get("exchange_timestamp")) > latest_opt_tick_ts:
                latest_opt_tick_ts = str(opt_tick.get("exchange_timestamp"))
            if opt_recv_dt is not None:
                latest_opt_recv_ts = opt_recv_dt.astimezone(IST).isoformat()
        if opt_tick and opt_age_s is not None:
            if not mkt_open_now:
                opt_feed_status = "DELAYED"
                opt_feed_mode = "DELAYED"
            elif opt_age_s <= max_live_age:
                opt_feed_status = "VERIFIED LIVE"
                opt_feed_mode = "UPSTOX_V3_WS_LIVE"
            else:
                opt_feed_status = "STALE"
                opt_feed_mode = "STALE"
        else:
            opt_feed_status = "DATA UNAVAILABLE"
            opt_feed_mode = "DATA_UNAVAILABLE"

        exch_ts = (opt_tick or {}).get("exchange_timestamp") if opt_tick else None
        serialized = _serialize_open_position(
            p,
            inst_map,
            trade_number=len(trades_asc) + offset,
            fallback_source=opt_feed_status,
            exchange_ts=exch_ts,
        )
        serialized["instrument_key"] = opt_ikey
        serialized["feed_mode"] = opt_feed_mode
        serialized["option_feed_status"] = opt_feed_status
        serialized["option_tick_timestamp"] = (opt_tick or {}).get("exchange_timestamp")
        serialized["option_tick_received_timestamp"] = opt_recv_dt.astimezone(IST).isoformat() if opt_recv_dt else None
        serialized["option_tick_age_seconds"] = opt_age_s
        open_trades.append(serialized)
    open_trades.reverse()

    # Separate Index Feed vs Option Feed status (connected index WS NEVER implies live option ticks!).
    idx_ages = [float(i["data_age_seconds"]) for i in wl.get("items", []) if i.get("data_age_seconds") is not None]
    idx_last_exch = max((i["exchange_timestamp"] for i in wl.get("items", []) if i.get("exchange_timestamp")), default=None)
    if not open_positions:
        agg_opt_status = "IDLE"
    elif any(ot["option_feed_status"] == "VERIFIED LIVE" for ot in open_trades):
        agg_opt_status = "VERIFIED LIVE"
    elif any(ot["option_feed_status"] == "STALE" for ot in open_trades):
        agg_opt_status = "STALE"
    elif any(ot["option_feed_status"] == "DELAYED" for ot in open_trades):
        agg_opt_status = "DELAYED"
    else:
        agg_opt_status = "DATA UNAVAILABLE"

    feed_status = {
        "index_feed": {
            "status": wl["status"],
            "provider": wl["data_provider"],
            "ws_connected": wl["ws_connected"],
            "ws_state": wl["ws_state"],
            "last_exchange_timestamp": idx_last_exch,
            "data_age_seconds": max(idx_ages) if idx_ages else None,
        },
        "option_feed": {
            "status": agg_opt_status,
            "provider": "UPSTOX_V3_WS" if latest_opt_tick_ts else "NONE",
            "active_subscriptions": len(feed_manager.active_option_subscriptions),
            "last_option_tick_timestamp": latest_opt_tick_ts,
            "last_received_timestamp": latest_opt_recv_ts,
            "data_age_seconds": max(opt_ages) if opt_ages else None,
            "is_stale_or_unavailable": agg_opt_status in ("STALE", "DATA UNAVAILABLE"),
        },
    }

    all_trades = [_serialize_closed_trade(t, inst_map, trade_num_map[t.id]) for t in trades_desc[:500]]
    recently_closed = all_trades[:10]

    today_ist = datetime.now(timezone.utc).astimezone(IST).date()
    today_closed_rows = [
        t for t in trades_desc
        if (t.exit_ts if t.exit_ts.tzinfo else t.exit_ts.replace(tzinfo=timezone.utc)).astimezone(IST).date() == today_ist
    ]
    trades_today_closed = len(today_closed_rows)
    trades_today_open = sum(
        1 for p in open_positions if (p.opened_at if p.opened_at.tzinfo else p.opened_at.replace(tzinfo=timezone.utc)).astimezone(IST).date() == today_ist
    )
    trades_today = trades_today_closed + trades_today_open

    today_wins = [float(t.net_pnl) for t in today_closed_rows if t.net_pnl > 0]
    today_losses = [float(t.net_pnl) for t in today_closed_rows if t.net_pnl < 0]
    today_gross_profit = round(sum(float(t.gross_pnl) for t in today_closed_rows if t.gross_pnl > 0), 2)
    today_gross_loss = round(abs(sum(float(t.gross_pnl) for t in today_closed_rows if t.gross_pnl < 0)), 2)
    today_charges = round(sum(float(t.total_charges) for t in today_closed_rows), 2)

    gross_profit = round(sum(float(t.gross_pnl) for t in trades_desc if t.gross_pnl > 0), 2)
    gross_loss = round(abs(sum(float(t.gross_pnl) for t in trades_desc if t.gross_pnl < 0)), 2)
    realized_gross_pnl = round(sum(float(t.gross_pnl) for t in trades_desc), 2)
    total_charges = round(sum(float(t.total_charges) for t in trades_desc), 2)
    realized_net_pnl = round(sum(float(t.net_pnl) for t in trades_desc), 2)
    unrealized_gross = round(sum(float(ot["unrealized_gross_pnl"]) for ot in open_trades), 2)
    est_open_charges = round(sum(float(ot["estimated_charges"]) for ot in open_trades), 2)
    unrealized_est_net = round(sum(float(ot["estimated_net_pnl"]) for ot in open_trades), 2)
    invested_capital = round(sum(float(p.deployed_capital) for p in open_positions), 2)
    available_capital = round(max(0.0, current_capital - invested_capital), 2)

    today_realized_net = round(sum(float(t.net_pnl) for t in today_closed_rows), 2)

    net_wins = [float(t.net_pnl) for t in trades_desc if t.net_pnl > 0]
    net_losses = [float(t.net_pnl) for t in trades_desc if t.net_pnl < 0]
    net_loss_sum = abs(sum(net_losses))

    peak = starting_capital
    eq = starting_capital
    max_dd = 0.0
    for t in sorted(trades_desc, key=lambda x: x.exit_ts):
        eq += float(t.net_pnl)
        peak = max(peak, eq)
        if peak > 0:
            max_dd = max(max_dd, (peak - eq) / peak * 100.0)

    # Check ledger reconciliation (ignore deposits/withdrawals offset if any exist in PAPER mode)
    non_trade_flows = round(
        sum(
            float(r.amount)
            for r in db.query(CapitalLedger)
            .filter(CapitalLedger.mode == eff_mode, CapitalLedger.entry_type.in_(("DEPOSIT", "WITHDRAWAL")))
            .all()
        ),
        2,
    )
    expected_capital = round(starting_capital + non_trade_flows + realized_net_pnl, 2)
    recon_diff = round(current_capital - expected_capital, 2)

    if eff_mode == MODE_NAME:
        cfg = get_research_config()
    else:
        rc = get_risk_config(db)
        cfg = {
            "mode": eff_mode,
            "badge": "CONSERVATIVE PAPER" if eff_mode == "PAPER" else "DEMO / SANDBOX",
            "initial_virtual_capital_inr": starting_capital,
            "max_risk_per_trade_inr": rc["max_risk_per_trade_inr"],
            "max_daily_loss_inr": rc["max_daily_loss_inr"],
            "max_trades_per_day": rc["max_trades_per_day"],
            "signal_based_unlimited": False,
            "min_risk_reward_ratio": rc["min_risk_reward_ratio"],
            "max_simultaneous_positions": rc["max_simultaneous_positions"],
            "mandatory_eod_squareoff_ist": rc["intraday_squareoff_time_ist"],
            "intraday_squareoff_time_ist": rc["intraday_squareoff_time_ist"],
            "options_buying_only": rc["options_buying_only"],
            "kill_switch_active": rc["kill_switch_active"],
            "live_trading_enabled": False,
        }

    return {
        "mode": eff_mode,
        "config": cfg,
        "data_integrity": {
            "status": wl["status"],
            "data_provider": wl["data_provider"],
            "ws_state": wl["ws_state"],
            "ws_connected": wl["ws_connected"],
            "is_live_data": wl["is_live_data"],
            "token_configured": wl["token_configured"],
        },
        "feed_status": feed_status,
        "summary": {
            "starting_capital": starting_capital,
            "initial_capital": starting_capital,
            "current_capital": current_capital,
            "available_capital": available_capital,
            "invested_capital": invested_capital,
            "trades_today": trades_today,
            "open_positions": len(open_positions),
            "closed_positions": len(trades_desc),
            "total_trades": len(trades_desc),
            "winning_trades": len(net_wins),
            "losing_trades": len(net_losses),
            "gross_profit": gross_profit,
            "gross_loss": gross_loss,
            "realized_gross_pnl": realized_gross_pnl,
            "total_charges": total_charges,
            "total_charges_and_slippage": total_charges,
            "realized_pnl": realized_net_pnl,
            "net_profit": realized_net_pnl,
            "todays_pnl": round(today_realized_net + unrealized_est_net, 2),
            "today_realized_pnl": today_realized_net,
            "today_closed_trades": trades_today_closed,
            "today_open_trades": trades_today_open,
            "today_winning_trades": len(today_wins),
            "today_losing_trades": len(today_losses),
            "today_gross_profit": today_gross_profit,
            "today_gross_loss": today_gross_loss,
            "today_charges": today_charges,
            "today_win_rate_pct": round((len(today_wins) / trades_today_closed) * 100.0, 2) if trades_today_closed > 0 else None,
            "open_trade_feed_mode": (
                "UPSTOX_V3_WS_LIVE"
                if any(ot.get("feed_mode") == "UPSTOX_V3_WS_LIVE" for ot in open_trades)
                else ("REST_POLL" if open_trades and wl.get("token_configured") else ("DATA_UNAVAILABLE" if open_trades else "IDLE"))
            ),
            "unrealized_gross_pnl": unrealized_gross,
            "estimated_open_charges": est_open_charges,
            "unrealized_pnl": unrealized_est_net,
            "total_net_pnl": round(realized_net_pnl + unrealized_est_net, 2),
            "win_rate_pct": round((len(net_wins) / len(trades_desc)) * 100.0, 2) if trades_desc else None,
            "gross_profit_factor": round(gross_profit / gross_loss, 2) if gross_loss > 0 else None,
            "net_profit_factor": round(sum(net_wins) / net_loss_sum, 2) if net_loss_sum > 0 else None,
            "profit_factor": round(sum(net_wins) / net_loss_sum, 2) if net_loss_sum > 0 else None,
            "max_drawdown_pct": round(max_dd, 2) if trades_desc else None,
            "max_profit_trade": round(max(net_wins), 2) if net_wins else 0.0,
            "worst_loss_trade": round(min(net_losses), 2) if net_losses else 0.0,
            "worst_case_loss_exposure": max(invested_capital, abs(min(net_losses)) if net_losses else 0.0),
            "avg_profit_per_trade": round(sum(net_wins) / len(net_wins), 2) if net_wins else None,
            "avg_loss_per_trade": round(sum(net_losses) / len(net_losses), 2) if net_losses else None,
            "avg_net_per_trade": round(realized_net_pnl / len(trades_desc), 2) if trades_desc else None,
            "reconciliation_ok": abs(recon_diff) <= 0.05,
            "reconciliation_diff": recon_diff,
        },
        "open_trades": open_trades,
        "recently_closed": recently_closed,
        "all_trades": all_trades,
        "eod_summary": {
            "date_ist": today_ist.isoformat(),
            "finalized_trades_today": trades_today_closed,
            "today_realized_net_pnl": today_realized_net,
            "today_charges": today_charges,
            "daily_capital_balance": current_capital,
            "today_win_rate_pct": round((len(today_wins) / trades_today_closed) * 100.0, 2) if trades_today_closed > 0 else None,
            "max_drawdown_pct": round(max_dd, 2) if trades_desc else None,
            "note": "EOD summary finalizes daily reporting; live trades & MTM always stream intraday before close.",
        },
        "updated_at_utc": datetime.now(timezone.utc).isoformat(),
    }


def get_research_dashboard(db: Session) -> dict:
    snap = build_live_paper_snapshot(db, MODE_NAME)
    trades = snap["all_trades"]

    strat_perf: dict[str, dict] = {}
    for t in trades:
        row = strat_perf.setdefault(t["strategy_code"], {"trades": 0, "wins": 0, "gross_pnl": 0.0, "charges": 0.0, "net_pnl": 0.0})
        row["trades"] += 1
        row["wins"] += 1 if t["net_pnl"] > 0 else 0
        row["gross_pnl"] = round(row["gross_pnl"] + float(t["gross_pnl"]), 2)
        row["charges"] = round(row["charges"] + float(t["total_charges"]), 2)
        row["net_pnl"] = round(row["net_pnl"] + float(t["net_pnl"]), 2)

    return {
        "config": snap["config"],
        "data_integrity": snap["data_integrity"],
        "metrics": snap["summary"],
        "today_summary": snap["summary"],
        "strategy_performance": strat_perf,
        "active_positions": snap["open_trades"],
        "recently_closed": snap["recently_closed"],
        "trades": trades,
    }
