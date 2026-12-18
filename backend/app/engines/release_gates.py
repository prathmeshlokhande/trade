"""Single authoritative Release Gate & Live Readiness Engine (unifies runtime & mandatory gates)."""

from typing import Any
from sqlalchemy.orm import Session

from backend.app.core.config import get_settings
from backend.app.db.models import BrokerConfig, Trade


def evaluate_all_release_gates(db: Session, kill_switch_active: bool, active_data_source: str) -> dict[str, Any]:
    settings = get_settings()
    live_brokers = (
        db.query(BrokerConfig)
        .filter(BrokerConfig.supports_live.is_(True), BrokerConfig.connection_status == "CONNECTED_VERIFIED")
        .count()
    )
    verified_paper_trades = db.query(Trade).filter(Trade.mode == "PAPER", Trade.verification_status == "VERIFIED").count()
    verified_days = len(
        {t.exit_ts.date() for t in db.query(Trade).filter(Trade.mode == "PAPER", Trade.verification_status == "VERIFIED").all()}
    )

    gates = [
        {
            "gate": 1,
            "id": "functional_integration_tests",
            "name": "Complete functional & integration testing",
            "status": "IN_PROGRESS",
            "passed": False,
            "detail": "Automated backend, strategy, property & E2E tests maintained; full CI run pending browser binaries if absent.",
        },
        {
            "gate": 2,
            "id": "critical_risk_controls",
            "name": "Critical risk controls verified (incl. kill switch clear)",
            "status": "CLEAR" if not kill_switch_active else "KILL_SWITCH_ACTIVE",
            "passed": False if kill_switch_active else False,
            "runtime_check_ok": not kill_switch_active,
            "detail": "Kill switch active — trading halted." if kill_switch_active else "Kill switch clear; broker-side sync still pending.",
        },
        {
            "gate": 3,
            "id": "verified_historical_backtest",
            "name": "Realistic historical backtesting (verified option data)",
            "status": "PENDING",
            "passed": False,
            "detail": "Awaiting authorized historical option premium CSV/API dataset.",
        },
        {
            "gate": 4,
            "id": "oos_validation",
            "name": "Out-of-sample walk-forward validation",
            "status": "PENDING",
            "passed": False,
            "detail": "Requires verified historical data before evaluating OOS expectancy.",
        },
        {
            "gate": 5,
            "id": "forward_paper_20_days",
            "name": "At least 20 trading days of forward paper testing",
            "status": "PENDING",
            "passed": verified_days >= 20,
            "detail": f"{verified_days} / 20 verified paper trading days completed.",
        },
        {
            "gate": 6,
            "id": "forward_paper_50_100_trades",
            "name": "50–100 verified paper trades (without forcing frequency)",
            "status": "PENDING",
            "passed": verified_paper_trades >= 50,
            "detail": f"{verified_paper_trades} / 50 verified paper trades recorded.",
        },
        {
            "gate": 7,
            "id": "positive_net_expectancy",
            "name": "Positive net expectancy after all costs",
            "status": "PENDING",
            "passed": False,
            "detail": "Requires verified trade sample.",
        },
        {
            "gate": 8,
            "id": "drawdown_stability_review",
            "name": "Maximum drawdown & strategy stability review",
            "status": "PENDING",
            "passed": False,
            "detail": "Requires verified sample.",
        },
        {
            "gate": 9,
            "id": "regulatory_and_broker_verified",
            "name": "Authorized broker session & SEBI/NSE/BSE compliance verified",
            "status": "PENDING",
            "passed": bool(live_brokers > 0 and active_data_source not in ("SIMULATED", "CSV_REPLAY", "")),
            "detail": f"Verified live brokers: {live_brokers}; active data source: {active_data_source}.",
        },
        {
            "gate": 10,
            "id": "explicit_user_approval_and_env",
            "name": "Explicit user approval & LIVE_TRADING_ENABLED=true",
            "status": "LOCKED",
            "passed": bool(settings.live_trading_enabled),
            "detail": "Hard-locked to false by default in development.",
        },
    ]

    passed_count = sum(1 for g in gates if g["passed"])
    all_passed = passed_count == len(gates)
    return {
        "live_trading_enabled": False if not all_passed else True,
        "locked": not all_passed,
        "release_gates_passed": passed_count,
        "release_gates_total": len(gates),
        "gates": gates,
        "runtime_checks": {
            "env_flag_enabled": bool(settings.live_trading_enabled),
            "kill_switch_clear": not kill_switch_active,
            "verified_live_data": active_data_source not in ("SIMULATED", "CSV_REPLAY", ""),
            "verified_broker_count": live_brokers,
        },
    }
