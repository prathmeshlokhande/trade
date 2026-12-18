"""M11 & M12 routes: Broker Setup Wizard, Live Diagnostics, Historical CSV Validation, Leaderboard, Auto-Paper Gate."""

import csv
import io
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.app.core.config import get_settings
from backend.app.db.models import Instrument, Strategy, Trade
from backend.app.db.session import get_db
from backend.app.engines.data_quality import DataQualityEngine
from backend.app.engines.market_calendar import is_market_open_ist, next_reference_expiry
from backend.app.services.risk_service import get_setting

router = APIRouter(prefix="/api/v1/m11-m12", tags=["m11-m12"])


class CsvImportRequest(BaseModel):
    symbol: str = Field(default="NIFTY")
    timeframe: str = Field(default="5m")
    csv_content: str = Field(min_length=10)
    expected_lot_size: int | None = Field(default=None, gt=0)
    source_label: str = Field(default="USER_CSV_UNVERIFIED")


@router.get("/broker-wizard")
def broker_setup_wizard():
    settings = get_settings()
    return {
        "security_warning": "Never share passwords, TOTP secrets, or API keys in chat. Configure them locally in .env only.",
        "brokers": [
            {
                "code": "ANGEL_ONE",
                "name": "Angel One SmartAPI",
                "recommended_free": True,
                "pricing": "Free (₹0 subscription; standard brokerage on live trades)",
                "docs_url": "https://smartapi.angelbroking.com/docs",
                "account_requirements": "Angel One demat/trading account + SmartAPI developer app + TOTP enabled",
                "env_keys_required": ["ANGEL_ONE_API_KEY", "ANGEL_ONE_CLIENT_ID", "ANGEL_ONE_PIN", "ANGEL_ONE_TOTP_SECRET"],
                "configured": all(settings.has_broker_keys("ANGEL_ONE")),
                "token_expiry": "Daily session JWT (re-authenticated via TOTP)",
                "ws_health": "DISCONNECTED_NO_CREDS" if not all(settings.has_broker_keys("ANGEL_ONE")) else "NOT_STARTED",
                "last_exchange_ts": None,
                "latency_ms": None,
                "reconnect_policy": "Exponential backoff 1s -> 30s cap",
            },
            {
                "code": "UPSTOX",
                "name": "Upstox API",
                "recommended_free": True,
                "pricing": "Free standard developer tier (standard brokerage on live trades)",
                "docs_url": "https://upstox.com/developer/api-documentation/",
                "account_requirements": "Upstox trading account + Developer App + OAuth2 redirect URL",
                "env_keys_required": ["UPSTOX_API_KEY", "UPSTOX_API_SECRET", "UPSTOX_REDIRECT_URI"],
                "configured": all(settings.has_broker_keys("UPSTOX")),
                "token_expiry": "Daily OAuth2 access token",
                "ws_health": "DISCONNECTED_NO_CREDS" if not all(settings.has_broker_keys("UPSTOX")) else "NOT_STARTED",
                "last_exchange_ts": None,
                "latency_ms": None,
                "reconnect_policy": "Exponential backoff 1s -> 30s cap",
            },
            {
                "code": "GROWW",
                "name": "Groww API",
                "recommended_free": False,
                "pricing": "Paid: ₹499 + taxes/month for live data & option chain",
                "docs_url": "https://groww.in/trade-api/docs",
                "account_requirements": "Groww trading account + active paid API subscription",
                "env_keys_required": ["GROWW_API_KEY", "GROWW_API_SECRET"],
                "configured": all(settings.has_broker_keys("GROWW")),
                "token_expiry": "Daily / TOTP session token",
                "ws_health": "DISCONNECTED_NO_CREDS" if not all(settings.has_broker_keys("GROWW")) else "NOT_STARTED",
                "last_exchange_ts": None,
                "latency_ms": None,
                "reconnect_policy": "Exponential backoff 1s -> 30s cap",
            },
        ],
    }


@router.get("/diagnostics")
def live_market_diagnostics(db: Session = Depends(get_db)):
    settings = get_settings()
    active_source = str(get_setting(db, "active_data_source", "SIMULATED"))
    instruments = db.query(Instrument).order_by(Instrument.id).all()
    return {
        "timezone": "Asia/Kolkata",
        "market_open_ist": is_market_open_ist(),
        "active_data_source": active_source,
        "is_live_data": False,
        "freshness_threshold_seconds": settings.max_data_staleness_seconds,
        "fallback_policy": "STRICT: Returns NO TRADE when required verified data is unavailable; never substitutes SIMULATED data.",
        "instruments": [
            {
                "symbol": i.symbol,
                "exchange": i.exchange,
                "lot_size": i.lot_size,
                "lot_size_verified": i.lot_size_verified,
                "reference_next_expiry": next_reference_expiry(i.symbol),
                "expiry_verified": False,
            }
            for i in instruments
        ],
    }


@router.post("/import-csv")
def import_and_validate_historical_csv(payload: CsvImportRequest):
    dq = DataQualityEngine()
    reader = csv.DictReader(io.StringIO(payload.csv_content))
    required_cols = {"timestamp", "open", "high", "low", "close"}
    if not reader.fieldnames or not required_cols.issubset({c.strip().lower() for c in reader.fieldnames}):
        raise HTTPException(status_code=400, detail="CSV must include columns: timestamp,open,high,low,close[,volume,oi,lot_size]")

    seen_ts: set[int] = set()
    timestamps: list[int] = []
    valid_count = 0
    errors: list[str] = []

    for row_num, row in enumerate(reader, start=2):
        norm = {k.strip().lower(): (v or "").strip() for k, v in row.items()}
        try:
            raw_ts = norm["timestamp"]
            ts_int = int(raw_ts) if raw_ts.isdigit() else int(datetime.fromisoformat(raw_ts.replace("Z", "+00:00")).timestamp())
            o, h, l, c = float(norm["open"]), float(norm["high"]), float(norm["low"]), float(norm["close"])
            vol = int(float(norm.get("volume") or 0))
            if payload.expected_lot_size and norm.get("lot_size"):
                if int(float(norm["lot_size"])) != payload.expected_lot_size:
                    errors.append(f"row {row_num}: INCONSISTENT_LOT_SIZE ({norm['lot_size']} != {payload.expected_lot_size})")
                    continue
        except (KeyError, ValueError) as exc:
            errors.append(f"row {row_num}: PARSE_ERROR ({exc})")
            continue

        if ts_int in seen_ts:
            errors.append(f"row {row_num}: DUPLICATE_TIMESTAMP")
            continue
        chk = dq.validate_candle(o, h, l, c, vol)
        if not chk.valid:
            errors.append(f"row {row_num}: {','.join(chk.reason_codes)}")
            continue
        seen_ts.add(ts_int)
        timestamps.append(ts_int)
        valid_count += 1

    tf_map = {"1m": 60, "3m": 180, "5m": 300, "15m": 900, "30m": 1800, "1h": 3600}
    gaps = dq.detect_candle_gaps(timestamps, tf_map.get(payload.timeframe, 300))
    return {
        "symbol": payload.symbol.upper(),
        "timeframe": payload.timeframe,
        "source_label": payload.source_label,
        "valid_rows": valid_count,
        "rejected_rows": len(errors),
        "errors_sample": errors[:20],
        "gaps_detected": gaps[:10],
        "ready_for_verified_backtest": valid_count >= 50 and len(errors) == 0 and payload.source_label.startswith("VERIFIED"),
    }


@router.get("/leaderboard")
def strategy_leaderboard(db: Session = Depends(get_db)):
    strategies = db.query(Strategy).order_by(Strategy.id).all()
    trades = db.query(Trade).filter(Trade.verification_status == "VERIFIED").all()
    rows = []
    for s in strategies:
        st_trades = [t for t in trades if t.strategy_code == s.code]
        n = len(st_trades)
        net = round(sum(t.net_pnl for t in st_trades), 2) if n else None
        wins = sum(1 for t in st_trades if t.net_pnl > 0)
        rows.append(
            {
                "code": s.code,
                "name": s.name,
                "category": s.category,
                "is_enabled": s.is_enabled,
                "validation_status": "VALIDATED" if n >= 50 and (net or 0) > 0 else "UNVALIDATED_INSUFFICIENT_DATA",
                "verified_trades": n,
                "win_rate_pct": round((wins / n) * 100, 2) if n else None,
                "net_pnl": net,
                "expectancy_per_trade": round(net / n, 2) if (n and net is not None) else None,
            }
        )
    return {
        "items": rows,
        "note": "Strategies remain UNVALIDATED until verified historical/forward evidence exists. No results fabricated.",
    }


@router.post("/paper-auto/cycle")
def run_auto_paper_cycle_check(db: Session = Depends(get_db)):
    """Safe autonomous cycle guard: returns NO TRADE unless verified data & validated enabled strategies exist."""
    active_source = str(get_setting(db, "active_data_source", "SIMULATED"))
    kill_active = bool(get_setting(db, "kill_switch_active", False))
    enabled_count = db.query(Strategy).filter(Strategy.is_enabled.is_(True)).count()

    reasons = []
    if kill_active:
        reasons.append("KILL_SWITCH_ACTIVE")
    if active_source in ("SIMULATED", "CSV_REPLAY", ""):
        reasons.append("VERIFIED_LIVE_DATA_UNAVAILABLE")
    if not is_market_open_ist():
        reasons.append("MARKET_CLOSED_IST")
    if enabled_count == 0:
        reasons.append("NO_VALIDATED_STRATEGIES_ENABLED")

    return {
        "decision": "NO TRADE",
        "executed": False,
        "reasons": reasons,
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
    }
