"""System Health Monitoring Engine & 10 Mandatory Release Gates tracker."""

from time import perf_counter
from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.app.core.config import get_settings
from backend.app.engines.event_bus import event_bus
from backend.app.engines.oms import recover_open_orders
from backend.app.engines.release_gates import evaluate_all_release_gates
from backend.app.services.risk_service import get_setting


def get_system_health_detail(db: Session) -> dict:
    settings = get_settings()
    t0 = perf_counter()
    db.execute(text("SELECT 1;"))
    db_latency_ms = round((perf_counter() - t0) * 1000, 2)

    kill_active = bool(get_setting(db, "kill_switch_active", False))
    active_source = str(get_setting(db, "active_data_source", "SIMULATED"))
    gate_report = evaluate_all_release_gates(db, kill_switch_active=kill_active, active_data_source=active_source)
    recovery = recover_open_orders(db)

    return {
        "status": "HALTED" if kill_active else "HEALTHY",
        "live_trading_enabled": gate_report["live_trading_enabled"],
        "env": settings.app_env,
        "database": {
            "dialect": db.bind.dialect.name if db.bind else "unknown",
            "ping_latency_ms": db_latency_ms,
        },
        "event_bus": event_bus.stats(),
        "order_recovery": {
            "open_orders_count": len(recovery["open"]),
            "unknown_orders_count": len(recovery["unknown_requires_reconciliation"]),
        },
        "runtime_checks": gate_report["runtime_checks"],
        "release_gates": gate_report["gates"],
        "release_gates_passed": gate_report["release_gates_passed"],
        "release_gates_total": gate_report["release_gates_total"],
    }
