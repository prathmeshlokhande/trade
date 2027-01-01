"""Idempotent database seed data for Phase 2 initialization."""

import json
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.core.config import get_settings
from backend.app.core.constants import STRATEGY_CATALOG
from backend.app.db.models import (
    AuditLog,
    BrokerConfig,
    CapitalLedger,
    Instrument,
    Notification,
    Strategy,
    SystemLog,
    SystemSetting,
)


def seed_database(db: Session) -> None:
    settings = get_settings()

    # 1. Core supported instruments (lot sizes marked unverified reference defaults)
    default_instruments = [
        ("NIFTY", "NIFTY 50", "NSE", "INDEX_OPT", "INDEX", 75, 0.05, 50, False),
        ("BANKNIFTY", "BANK NIFTY", "NSE", "INDEX_OPT", "INDEX", 30, 0.05, 100, False),
        ("SENSEX", "BSE SENSEX", "BSE", "INDEX_OPT", "INDEX", 20, 0.05, 100, False),
    ]
    for symbol, name, exch, seg, itype, lot, tick, step, verified in default_instruments:
        if not db.query(Instrument).filter(Instrument.symbol == symbol).first():
            db.add(
                Instrument(
                    symbol=symbol,
                    display_name=name,
                    exchange=exch,
                    segment=seg,
                    instrument_type=itype,
                    lot_size=lot,
                    tick_size=tick,
                    strike_step=step,
                    lot_size_verified=verified,
                    is_active=True,
                )
            )

    # 2. Sole active quantitative strategy: 50 EMA Pullback + Engulfing (remove all legacy strategies).
    allowed_codes = {code for code, _, _, _ in STRATEGY_CATALOG}
    db.query(Strategy).filter(~Strategy.code.in_(allowed_codes)).delete(synchronize_session=False)
    for code, name, category, params in STRATEGY_CATALOG:
        existing_strat = db.query(Strategy).filter(Strategy.code == code).first()
        if not existing_strat:
            db.add(
                Strategy(
                    code=code,
                    name=name,
                    category=category,
                    is_enabled=True,
                    is_implemented=True,
                    status="ACTIVE_BACKTESTED",
                    parameters_json=json.dumps(params),
                )
            )
        else:
            existing_strat.name = name
            existing_strat.category = category
            existing_strat.is_enabled = True
            existing_strat.is_implemented = True
            existing_strat.status = "ACTIVE_BACKTESTED"
            existing_strat.parameters_json = json.dumps(params)

    # 3. Broker adapter registry (zero secrets stored in DB)
    default_brokers = [
        ("SIMULATED", "Simulated Dev Feed", True, False, "ACTIVE_SIMULATED", "Development & UI testing only. Never used for real orders."),
        ("CSV_REPLAY", "Historical CSV Replay", False, False, "READY_PHASE_3", "Upload verified historical CSV candles/option chains in Phase 3."),
        ("GROWW", "Groww API", False, True, "NOT_CONFIGURED", "Verify current Groww API eligibility, data licensing, and SEBI algo requirements."),
        ("ANGEL_ONE", "Angel One SmartAPI", False, True, "NOT_CONFIGURED", "Requires authorized SmartAPI app, TOTP, static IP where required, and compliance checks."),
        ("UPSTOX", "Upstox API", False, True, "NOT_CONFIGURED", "Requires OAuth2 redirect flow, authorized subscription, and exchange compliance verification."),
    ]
    for code, name, enabled, live_cap, status, notes in default_brokers:
        if not db.query(BrokerConfig).filter(BrokerConfig.broker_code == code).first():
            db.add(
                BrokerConfig(
                    broker_code=code,
                    display_name=name,
                    is_enabled=enabled,
                    supports_live=live_cap,
                    connection_status=status,
                    compliance_notes=notes,
                )
            )

    # 4. System & risk settings
    default_settings = [
        ("trading_mode", "PAPER", "SYSTEM", "Current active operating mode (PAPER by default)."),
        ("kill_switch_active", False, "RISK", "Emergency halt flag blocking all trade entries."),
        ("kill_switch_reason", "", "RISK", "Reason provided when emergency kill switch was triggered."),
        ("active_data_source", "SIMULATED", "DATA", "Active market data source label."),
        ("initial_capital_inr", settings.initial_capital_inr, "RISK", "Starting virtual capital in INR."),
        ("max_risk_per_trade_inr", settings.max_risk_per_trade_inr, "RISK", "Maximum planned risk per trade (INR)."),
        ("max_daily_loss_inr", settings.max_daily_loss_inr, "RISK", "Maximum planned daily loss limit (INR)."),
        ("max_trades_per_day", settings.max_trades_per_day, "RISK", "Maximum allowed trades per trading day."),
        ("min_risk_reward_ratio", settings.min_risk_reward_ratio, "RISK", "Minimum net risk-to-reward ratio after costs."),
        ("max_simultaneous_positions", settings.max_simultaneous_positions, "RISK", "Maximum simultaneous open option positions."),
        ("intraday_squareoff_time_ist", settings.intraday_squareoff_time_ist, "RISK", "Intraday auto square-off time (IST)."),
        ("options_buying_only", True, "RISK", "Restrict execution to long CE/PE options buying only."),
        ("reinvest_profits", False, "CAPITAL", "Auto-reflect verified realized profit in available capital."),
        ("auto_scale_live_risk", False, "CAPITAL", "Must remain false; live risk increases require explicit approval."),
        ("theme", "dark", "UI", "Dashboard visual theme."),
        ("notifications_enabled", True, "NOTIFICATIONS", "Record dashboard notifications for system & risk events."),
    ]
    for key, val, cat, desc in default_settings:
        if not db.query(SystemSetting).filter(SystemSetting.key == key).first():
            db.add(
                SystemSetting(
                    key=key,
                    value_json=json.dumps(val),
                    category=cat,
                    description=desc,
                )
            )

    # 5. Initial capital ledger entry (from configured INITIAL_CAPITAL_INR) — concurrency-safe
    if db.query(CapitalLedger).count() == 0:
        try:
            with db.begin_nested():
                db.add(
                    CapitalLedger(
                        entry_type="INITIAL",
                        amount=settings.initial_capital_inr,
                        balance_after=settings.initial_capital_inr,
                        mode="PAPER",
                        reference_id="INIT-001",
                        description=f"Initial virtual paper trading capital (INR {settings.initial_capital_inr:,.2f}).",
                        verification_status="SIMULATED",
                    )
                )
                db.flush()
        except IntegrityError:
            pass

    # 6. Initial system log & notification (transparent startup audit)
    if db.query(SystemLog).count() == 0:
        db.add(
            SystemLog(
                level="INFO",
                module="bootstrap",
                message="Initialized AI ALGO TRADING PRO database in PAPER TRADING mode with SIMULATED data source. LIVE TRADING is locked OFF.",
                metadata_json=json.dumps({"live_trading_enabled": False, "data_source": "SIMULATED"}),
            )
        )
        db.add(
            Notification(
                channel="DASHBOARD",
                event_type="SYSTEM_BOOT",
                severity="INFO",
                title="Platform Ready (PAPER TRADING)",
                message="Database initialized with INR 25,000 virtual capital. Live trading is strictly disabled; all market quotes are SIMULATED until an authorized data feed is connected.",
                status="RECORDED",
            )
        )
        db.add(
            AuditLog(
                actor="system",
                action="DB_INITIALIZED",
                resource="database",
                status="OK",
                details_json=json.dumps({"mode": "PAPER", "live_locked": True}),
            )
        )

    db.commit()
