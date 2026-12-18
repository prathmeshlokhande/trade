"""Measured Performance Benchmarks (P50/P95/P99, throughput, concurrency, DB write, memory, recovery)."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from time import perf_counter
import tracemalloc
import numpy as np
import pandas as pd

from backend.app.db.session import SessionLocal
from backend.app.engines.charges import calculate_option_round_trip_charges
from backend.app.engines.data_quality import DataQualityEngine
from backend.app.engines.event_bus import Event, EventBus
from backend.app.engines.health_monitor import get_system_health_detail
from backend.app.engines.oms import recover_open_orders
from backend.app.engines.strategies import build_all_strategies
from backend.app.services.market_data import generate_simulated_candles


def _pct(samples: list[float], p: float) -> float:
    return round(float(np.percentile(samples, p)), 4) if samples else 0.0


def main() -> None:
    tracemalloc.start()

    # 1. Tick DQ throughput + P50/P95/P99
    dq = DataQualityEngine(max_staleness_seconds=999999)
    base_ts = datetime.now(timezone.utc)
    tick_latencies_ms = []
    t_start = perf_counter()
    for i in range(2000):
        t0 = perf_counter()
        dq.validate_tick("NIFTY", 24100.0 + i * 0.05, base_ts + timedelta(milliseconds=i * 5), bid=24099.5, ask=24100.5, now_utc=base_ts + timedelta(seconds=30))
        tick_latencies_ms.append((perf_counter() - t0) * 1000.0)
    tick_total_s = perf_counter() - t_start

    # 2. Event bus throughput
    bus = EventBus()
    bus.subscribe("bench", lambda _e: None)
    t0 = perf_counter()
    for i in range(5000):
        bus.publish(Event(topic="bench", payload={"i": i}))
    bus_s = perf_counter() - t0

    # 3. Concurrent 20-strategy execution latency
    df = pd.DataFrame(generate_simulated_candles("NIFTY", "5m", 90)["candles"])
    strategies = build_all_strategies()
    t0 = perf_counter()
    with ThreadPoolExecutor(max_workers=4) as ex:
        list(ex.map(lambda s: s.evaluate(df, {"vix": 13.5, "pcr_oi": 1.05}), strategies))
    concurrent_strat_ms = (perf_counter() - t0) * 1000.0

    # 4. Charge calc P50/P95/P99
    charge_lat_ms = []
    for _ in range(1000):
        t0 = perf_counter()
        calculate_option_round_trip_charges(100.0, 94.0, 25, "NSE")
        charge_lat_ms.append((perf_counter() - t0) * 1000.0)

    # 5. DB ping + restart order recovery latency
    db = SessionLocal()
    try:
        t0 = perf_counter()
        health = get_system_health_detail(db)
        rec = recover_open_orders(db)
        recovery_ms = (perf_counter() - t0) * 1000.0
    finally:
        db.close()

    cur_mem, peak_mem = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    report = {
        "scope_note": "Local computational benchmarks only — NOT actual broker network/exchange execution latency.",
        "sustained_ticks_per_sec": round(2000.0 / max(tick_total_s, 1e-6), 0),
        "tick_dq_p50_ms": _pct(tick_latencies_ms, 50),
        "tick_dq_p95_ms": _pct(tick_latencies_ms, 95),
        "tick_dq_p99_ms": _pct(tick_latencies_ms, 99),
        "event_bus_msgs_per_sec": round(5000.0 / max(bus_s, 1e-6), 0),
        "concurrent_20_strategies_ms": round(concurrent_strat_ms, 2),
        "charge_calc_p50_ms": _pct(charge_lat_ms, 50),
        "charge_calc_p95_ms": _pct(charge_lat_ms, 95),
        "charge_calc_p99_ms": _pct(charge_lat_ms, 99),
        "db_ping_latency_ms": health["database"]["ping_latency_ms"],
        "restart_order_recovery_ms": round(recovery_ms, 2),
        "open_orders_recovered": len(rec["open"]),
        "python_traced_mem_mb": round(cur_mem / (1024 * 1024), 2),
        "python_peak_mem_mb": round(peak_mem / (1024 * 1024), 2),
    }

    Path("reports").mkdir(exist_ok=True)
    Path("reports/benchmarks.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
