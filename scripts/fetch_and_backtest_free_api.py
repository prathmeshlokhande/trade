"""Fetch REAL public historical Indian index data via Yahoo Finance (yfinance, free, no auth)
and evaluate all 20 strategies on actual directional NIFTY 50 index candles.

IMPORTANT HONESTY NOTE:
- Yahoo Finance provides REAL historical UNDERLYING INDEX OHLCV (^NSEI, ^NSEBANK, ^BSESN, ^INDIAVIX).
- It does NOT provide historical NSE/BSE CE/PE option premiums, bid/ask, IV, or OI chains.
- Results below measure DIRECTIONAL INDEX SIGNAL ACCURACY (in index points, entry at next bar open,
  conservative SL-first ordering). Do NOT confuse index directional accuracy with real option buying P&L!
"""

import csv
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
from urllib.parse import quote
import httpx
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.app.engines.strategies import build_all_strategies


def _fetch_yahoo_v8(ticker: str, range_str: str, interval: str) -> pd.DataFrame:
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{quote(ticker)}?range={range_str}&interval={interval}"
    resp = httpx.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=20.0)
    resp.raise_for_status()
    payload = resp.json()
    result = payload["chart"]["result"][0]
    ts_list = result.get("timestamp") or []
    quote_data = result["indicators"]["quote"][0]
    rows = []
    for i, ts in enumerate(ts_list):
        o = quote_data["open"][i]
        h = quote_data["high"][i]
        l = quote_data["low"][i]
        c = quote_data["close"][i]
        v = quote_data["volume"][i] or 0
        if None in (o, h, l, c):
            continue
        if o <= 0 or h < l or c <= 0:
            continue
        dt_ist = datetime.fromtimestamp(int(ts), tz=timezone.utc).astimezone(pd.Timestamp.now("Asia/Kolkata").tz)
        rows.append(
            {
                "timestamp": int(ts),
                "datetime_ist": dt_ist.strftime("%Y-%m-%d %H:%M:%S"),
                "open": round(float(o), 2),
                "high": round(float(h), 2),
                "low": round(float(l), 2),
                "close": round(float(c), 2),
                "volume": int(v),
            }
        )
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    return df.drop_duplicates(subset=["timestamp"]).sort_values("timestamp").reset_index(drop=True)


def fetch_real_data() -> dict[str, pd.DataFrame]:
    hist_dir = ROOT / "data" / "historical"
    hist_dir.mkdir(parents=True, exist_ok=True)
    targets = [
        ("NIFTY_1h_real", "^NSEI", "90d", "1h"),
        ("NIFTY_5m_real", "^NSEI", "60d", "5m"),
        ("BANKNIFTY_1h_real", "^NSEBANK", "90d", "1h"),
        ("SENSEX_1h_real", "^BSESN", "90d", "1h"),
        ("INDIAVIX_1d_real", "^INDIAVIX", "90d", "1d"),
    ]
    loaded: dict[str, pd.DataFrame] = {}
    for name, ticker, period, interval in targets:
        try:
            df = _fetch_yahoo_v8(ticker, period, interval)
            if not df.empty:
                df.to_csv(hist_dir / f"{name}.csv", index=False)
                loaded[name] = df
                print(f"FETCHED {name}: {len(df)} bars ({df['datetime_ist'].iloc[0]} -> {df['datetime_ist'].iloc[-1]})")
            else:
                print(f"EMPTY {name} ({ticker})")
        except Exception as exc:
            print(f"FAILED {name} ({ticker}): {type(exc).__name__}: {exc}")
    return loaded


def backtest_index_directional(df: pd.DataFrame, dataset_name: str, vix_latest: float | None = None) -> tuple[list[dict], list[dict]]:
    """Evaluate all 20 strategies causally on real underlying index candles."""
    strategies = build_all_strategies()
    summary_rows: list[dict] = []
    trade_rows: list[dict] = []

    for strat in strategies:
        if strat.code == "MARKET_REGIME":
            continue
        wins = 0
        losses = 0
        ambig = 0
        net_pts = 0.0
        gross_win_pts = 0.0
        gross_loss_pts = 0.0
        max_consec_loss = 0
        cur_consec_loss = 0
        in_pos = False
        pos: dict = {}

        start_idx = max(55, strat.min_bars)
        for i in range(start_idx, len(df) - 1):
            cur_bar = df.iloc[i]
            nxt_bar = df.iloc[i + 1]

            if in_pos:
                h, l, c = float(cur_bar["high"]), float(cur_bar["low"]), float(cur_bar["close"])
                side = pos["action"]
                sl, tp = pos["sl"], pos["tp"]
                hit_sl = (l <= sl) if side == "BUY CALL" else (h >= sl)
                hit_tp = (h >= tp) if side == "BUY CALL" else (l <= tp)
                exit_p = None
                reason = ""
                if hit_sl and hit_tp:
                    ambig += 1
                    exit_p, reason = sl, "AMBIGUOUS_SL_FIRST"
                elif hit_sl:
                    exit_p, reason = sl, "STOP_LOSS"
                elif hit_tp:
                    exit_p, reason = tp, "TARGET_HIT"
                elif (i - pos["entry_idx"]) >= 12:
                    exit_p, reason = c, "TIME_EXIT_12BAR"

                if exit_p is not None:
                    pts = (exit_p - pos["entry_price"]) if side == "BUY CALL" else (pos["entry_price"] - exit_p)
                    pts = round(pts, 2)
                    net_pts += pts
                    if pts > 0:
                        wins += 1
                        gross_win_pts += pts
                        cur_consec_loss = 0
                    else:
                        losses += 1
                        gross_loss_pts += abs(pts)
                        cur_consec_loss += 1
                        max_consec_loss = max(max_consec_loss, cur_consec_loss)
                    trade_rows.append(
                        {
                            "dataset": dataset_name,
                            "strategy": strat.code,
                            "action": side,
                            "entry_ist": pos["entry_ist"],
                            "exit_ist": cur_bar["datetime_ist"],
                            "entry_index": pos["entry_price"],
                            "exit_index": round(exit_p, 2),
                            "sl": sl,
                            "tp": tp,
                            "index_points": pts,
                            "exit_reason": reason,
                        }
                    )
                    in_pos = False
                    pos = {}
                continue

            # Causal rolling window up to bar `i` only (100 bars warmup); enter at bar `i+1` open!
            sig = strat.evaluate(df.iloc[max(0, i - 99) : i + 1], {"vix": vix_latest})
            if sig.action in ("BUY CALL", "BUY PUT") and sig.stop_loss_ref and sig.target_ref and sig.entry_ref:
                sl_dist = abs(sig.entry_ref - sig.stop_loss_ref)
                tp_dist = abs(sig.target_ref - sig.entry_ref)
                if sl_dist <= 0 or tp_dist <= 0:
                    continue
                fill_open = float(nxt_bar["open"])
                sl = round(fill_open - sl_dist, 2) if sig.action == "BUY CALL" else round(fill_open + sl_dist, 2)
                tp = round(fill_open + tp_dist, 2) if sig.action == "BUY CALL" else round(fill_open - tp_dist, 2)
                in_pos = True
                pos = {
                    "action": sig.action,
                    "entry_idx": i + 1,
                    "entry_ist": nxt_bar["datetime_ist"],
                    "entry_price": round(fill_open, 2),
                    "sl": sl,
                    "tp": tp,
                }

        total = wins + losses
        wr = round((wins / total) * 100.0, 2) if total else None
        pf = round(gross_win_pts / gross_loss_pts, 2) if gross_loss_pts > 0 else None
        exp = round(net_pts / total, 2) if total else None
        summary_rows.append(
            {
                "dataset": dataset_name,
                "strategy": strat.code,
                "trades": total,
                "wins": wins,
                "losses": losses,
                "win_rate_pct": wr,
                "net_index_points": round(net_pts, 2),
                "avg_points_per_trade": exp,
                "profit_factor_pts": pf,
                "max_consec_losses": max_consec_loss,
                "ambiguous_bars": ambig,
            }
        )

    return summary_rows, trade_rows


def main() -> None:
    hist_dir = ROOT / "data" / "historical"
    loaded: dict[str, pd.DataFrame] = {}
    for name in ("NIFTY_1h_real", "NIFTY_5m_real", "BANKNIFTY_1h_real", "SENSEX_1h_real", "INDIAVIX_1d_real"):
        csv_path = hist_dir / f"{name}.csv"
        if csv_path.exists():
            loaded[name] = pd.read_csv(csv_path)
            print(f"LOADED {name}: {len(loaded[name])} bars ({loaded[name]['datetime_ist'].iloc[0]} -> {loaded[name]['datetime_ist'].iloc[-1]})")
    if not loaded:
        loaded = fetch_real_data()
    if not loaded:
        print("NO DATA FETCHED")
        return

    vix_latest = None
    if "INDIAVIX_1d_real" in loaded and not loaded["INDIAVIX_1d_real"].empty:
        vix_latest = float(loaded["INDIAVIX_1d_real"]["close"].iloc[-1])
        print(f"Latest India VIX (^INDIAVIX): {vix_latest:.2f}")

    all_summaries: list[dict] = []
    all_trades: list[dict] = []
    for ds_name in ("NIFTY_1h_real", "NIFTY_5m_real"):
        if ds_name in loaded and len(loaded[ds_name]) >= 70:
            s_rows, t_rows = backtest_index_directional(loaded[ds_name], ds_name, vix_latest=vix_latest)
            all_summaries.extend(s_rows)
            all_trades.extend(t_rows)

    reports_dir = ROOT / "reports"
    reports_dir.mkdir(exist_ok=True)
    (reports_dir / "real_nifty_index_summary.json").write_text(json.dumps(all_summaries, indent=2), encoding="utf-8")

    if all_trades:
        with (reports_dir / "real_nifty_index_backdata.csv").open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=list(all_trades[0].keys()))
            writer.writeheader()
            writer.writerows(all_trades)

    print("\n=== REAL PUBLIC INDEX DIRECTIONAL RESULTS (Yahoo Finance ^NSEI) ===")
    print("NOTE: Index points ONLY — NOT real CE/PE option premiums or net rupee P&L!")
    for ds_name in ("NIFTY_1h_real", "NIFTY_5m_real"):
        rows = [r for r in all_summaries if r["dataset"] == ds_name]
        if not rows:
            continue
        print(f"\n--- {ds_name} ({len(loaded[ds_name])} bars: {loaded[ds_name]['datetime_ist'].iloc[0]} to {loaded[ds_name]['datetime_ist'].iloc[-1]}) ---")
        print(f"{'STRATEGY':18s} | {'TRD':>3s} | {'WIN':>3s} | {'LOSS':>4s} | {'WIN%':>6s} | {'NET_PTS':>9s} | {'AVG_PTS':>7s} | {'PF':>5s} | {'AMBIG':>5s}")
        for r in rows:
            wr = f"{r['win_rate_pct']:.1f}" if r["win_rate_pct"] is not None else "N/A"
            pf = f"{r['profit_factor_pts']:.2f}" if r["profit_factor_pts"] is not None else "N/A"
            avg = f"{r['avg_points_per_trade']:.2f}" if r["avg_points_per_trade"] is not None else "N/A"
            print(f"{r['strategy']:18s} | {r['trades']:3d} | {r['wins']:3d} | {r['losses']:4d} | {wr:>6s} | {r['net_index_points']:9.2f} | {avg:>7s} | {pf:>5s} | {r['ambiguous_bars']:5d}")


if __name__ == "__main__":
    main()
