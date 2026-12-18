# PERFORMANCE BENCHMARKS — AI ALGO TRADING PRO (MEASURED M9–M12)

> **Source:** Actual local execution of `python -m scripts.run_benchmarks` on Windows 11 / Python 3.12.6 (`reports/benchmarks.json`). Local computational benchmarks only — **NOT** actual broker network/exchange execution latency.

| Metric | Measured Value |
| --- | --- |
| Sustained Tick DQ Throughput | **`35,919 ticks/sec`** |
| Tick DQ Latency (P50 / P95 / P99) | **`0.0268 ms` / `0.0300 ms` / `0.0409 ms`** |
| Event Bus Throughput | **`84,366 msg/s`** |
| Concurrent 20-Strategy Evaluation (4 workers) | **`108.35 ms`** |
| Charge Calc Latency (P50 / P95 / P99) | **`0.0279 ms` / `0.0295 ms` / `0.0373 ms`** |
| SQLite DB Ping Latency | **`5.56 ms`** |
| Restart Order Recovery Latency | **`72.71 ms`** |
| Python Traced Memory (current / peak) | **`1.88 MB` / `1.90 MB`** |
