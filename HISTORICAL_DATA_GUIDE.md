# HISTORICAL DATA GUIDE — AI ALGO TRADING PRO (M12)

## Accepted CSV Format

Place authorized historical CSV files inside `data/historical/` or validate inline via `POST /api/v1/m11-m12/import-csv` (available directly in the **Backtesting** screen).

Required columns:
```csv
timestamp,open,high,low,close,volume,oi,lot_size
```

- `timestamp`: Unix epoch seconds OR ISO-8601 timestamp with timezone.
- Optional validation: pass `expected_lot_size` to catch inconsistent historical lot sizes across expiry cycles.

## Automated Quality Checks Performed

1. Missing/malformed fields (`PARSE_ERROR`)
2. Duplicate timestamps (`DUPLICATE_TIMESTAMP`)
3. Invalid/negative prices & OHLC violations (`INVALID_PRICE`, `INVALID_OHLC`)
4. Inconsistent historical lot size (`INCONSISTENT_LOT_SIZE`)
5. Missing candle gaps relative to timeframe (`gaps_detected[]`)
6. Provenance gate: `ready_for_verified_backtest` returns `true` **only** when `>= 50` valid rows, `0` errors, and `source_label` starts with `VERIFIED`.

## Strict Policy

Never synthesize historical option premiums from underlying index candles and present them as actual traded option prices.
