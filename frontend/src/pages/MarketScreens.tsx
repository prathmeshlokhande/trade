import { useEffect, useState } from "react";
import { api } from "../lib/api";
import type { CandleOverlays, CandlePoint, OptionChainResponse, OverviewData, ScreenId, WatchQuote } from "../types/api";
import { CandlestickChart } from "../components/CandlestickChart";
import { Badge, EmptyState, formatINR, KpiCard, Panel, SimulatedNotice } from "../components/ui";

export function OverviewScreen({
  overview,
  quotes,
  onNavigate,
}: {
  overview: OverviewData | null;
  quotes: WatchQuote[];
  onNavigate: (s: ScreenId) => void;
}) {
  if (!overview) {
    return <Panel title="Overview Dashboard">Loading platform telemetry...</Panel>;
  }
  const c = overview.cards;

  return (
    <div className="space-y-4">
      <SimulatedNotice text="All index prices and charts shown below are SIMULATED placeholders for Phase 2 UI verification. Real orders are strictly disabled (LIVE_TRADING_ENABLED=false)." />

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
        <KpiCard label="Current Capital" value={formatINR(c.current_capital)} sub={`Start: ${formatINR(c.starting_capital)}`} tone="info" />
        <KpiCard label="Today's P&L" value={formatINR(c.todays_pnl)} sub="Intraday net (realized + unrealized)" tone={c.todays_pnl >= 0 ? "good" : "bad"} />
        <KpiCard label="Total P&L" value={formatINR(c.total_pnl)} sub={`${c.total_trades} closed trades`} tone={c.total_pnl >= 0 ? "good" : "bad"} />
        <KpiCard label="Available Balance" value={formatINR(c.available_balance)} sub={`Deployed: ${formatINR(c.deployed_capital)}`} />
        <KpiCard label="Active Positions" value={String(c.active_positions)} sub={`Max allowed: ${overview.risk_config.max_simultaneous_positions}`} />
        <KpiCard label="Win Rate" value={c.win_rate_pct !== null ? `${c.win_rate_pct}%` : "N/A"} sub="No trades executed yet" />
        <KpiCard label="Maximum Drawdown" value={c.max_drawdown_pct !== null ? `${c.max_drawdown_pct}%` : "N/A"} sub="Calculated from verified ledger" />
        <KpiCard label="Profit Factor" value={c.profit_factor !== null ? String(c.profit_factor) : "N/A"} sub="Requires winning & losing trades" />
        <KpiCard label="Market Status" value={c.market_status.status} sub={c.market_status.session_hours} tone={c.market_status.is_open ? "good" : "warn"} />
        <KpiCard label="Broker Connection" value={c.broker_connection_status.split(" ")[0]} sub={c.broker_connection_status} tone="warn" />
        <KpiCard label="Data Freshness" value={c.data_freshness.label} sub={`Staleness: ${c.data_freshness.staleness_seconds}s (not live)`} tone="warn" />
        <KpiCard label="Operating Mode" value={c.operating_mode} sub={c.kill_switch_active ? "Emergency halt engaged" : "Live trading locked OFF"} tone={c.kill_switch_active ? "bad" : "info"} />
      </div>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        <Panel
          title="Simulated Index Watch"
          subtitle="NIFTY 50, BANK NIFTY & SENSEX reference stream"
          right={<button onClick={() => onNavigate("market-watch")} className="text-xs text-sky-400 hover:underline">Open Market Watch</button>}
          className="lg:col-span-2"
        >
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-terminal-border text-terminal-muted">
                <tr>
                  <th className="py-2 pr-3">Symbol</th>
                  <th className="py-2 pr-3">Exchange</th>
                  <th className="py-2 pr-3">LTP (SIM)</th>
                  <th className="py-2 pr-3">Change</th>
                  <th className="py-2 pr-3">Bid / Ask</th>
                  <th className="py-2">Source</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-terminal-border/60">
                {quotes.map((q) => (
                  <tr key={q.symbol}>
                    <td className="py-2.5 pr-3 font-semibold text-slate-100">{q.symbol}</td>
                    <td className="py-2.5 pr-3 text-slate-400">{q.exchange}</td>
                    <td className="py-2.5 pr-3 tabular-nums font-medium">{q.ltp.toFixed(2)}</td>
                    <td className={`py-2.5 pr-3 tabular-nums ${q.change >= 0 ? "text-emerald-400" : "text-rose-400"}`}>
                      {q.change >= 0 ? "+" : ""}{q.change.toFixed(2)} ({q.change_pct.toFixed(2)}%)
                    </td>
                    <td className="py-2.5 pr-3 tabular-nums text-slate-300">{q.bid.toFixed(2)} / {q.ask.toFixed(2)}</td>
                    <td className="py-2.5"><Badge variant="simulated">{q.data_source}</Badge></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Panel>

        <Panel
          title="Risk Guard Snapshot"
          subtitle="Active capital protection policy"
          right={<button onClick={() => onNavigate("risk")} className="text-xs text-sky-400 hover:underline">Manage Risk</button>}
        >
          <dl className="space-y-2 text-xs">
            <div className="flex justify-between"><dt className="text-terminal-muted">Max Risk / Trade</dt><dd className="font-semibold tabular-nums">{formatINR(overview.risk_config.max_risk_per_trade_inr)}</dd></div>
            <div className="flex justify-between"><dt className="text-terminal-muted">Max Daily Loss</dt><dd className="font-semibold tabular-nums">{formatINR(overview.risk_config.max_daily_loss_inr)}</dd></div>
            <div className="flex justify-between"><dt className="text-terminal-muted">Max Trades / Day</dt><dd className="font-semibold tabular-nums">{overview.risk_config.max_trades_per_day}</dd></div>
            <div className="flex justify-between"><dt className="text-terminal-muted">Min Net R:R</dt><dd className="font-semibold tabular-nums">1 : {overview.risk_config.min_risk_reward_ratio}</dd></div>
            <div className="flex justify-between"><dt className="text-terminal-muted">Options Buying Only</dt><dd><Badge variant="good">ENFORCED</Badge></dd></div>
            <div className="flex justify-between"><dt className="text-terminal-muted">Auto Square-off (IST)</dt><dd className="font-semibold tabular-nums">{overview.risk_config.intraday_squareoff_time_ist}</dd></div>
            <div className="flex justify-between"><dt className="text-terminal-muted">Kill Switch</dt><dd><Badge variant={overview.risk_config.kill_switch_active ? "bad" : "good"}>{overview.risk_config.kill_switch_active ? "ACTIVE" : "READY"}</Badge></dd></div>
          </dl>
        </Panel>
      </div>

      <Panel title="Verification & Provenance Summary" subtitle="Honest separation of simulated, verified, and unverified metrics">
        <div className="grid grid-cols-1 gap-3 text-xs sm:grid-cols-3">
          <div className="rounded-lg border border-terminal-border bg-terminal-surface p-3">
            <div className="text-terminal-muted">VERIFIED Trades</div>
            <div className="mt-1 text-lg font-semibold text-emerald-400">{overview.verification_summary.verified_trades}</div>
          </div>
          <div className="rounded-lg border border-terminal-border bg-terminal-surface p-3">
            <div className="text-terminal-muted">SIMULATED Trades</div>
            <div className="mt-1 text-lg font-semibold text-amber-300">{overview.verification_summary.simulated_trades}</div>
          </div>
          <div className="rounded-lg border border-terminal-border bg-terminal-surface p-3">
            <div className="text-terminal-muted">UNVERIFIED Trades</div>
            <div className="mt-1 text-lg font-semibold text-slate-300">{overview.verification_summary.unverified_trades}</div>
          </div>
        </div>
        <p className="mt-2 text-xs text-terminal-muted">{overview.verification_summary.note}</p>
      </Panel>
    </div>
  );
}

export function MarketWatchScreen({ quotes }: { quotes: WatchQuote[] }) {
  const [instruments, setInstruments] = useState<Array<{ symbol: string; display_name: string; exchange: string; lot_size: number; tick_size: number; strike_step: number; lot_size_verified: boolean }>>([]);
  const [note, setNote] = useState("");

  useEffect(() => {
    api.getInstruments().then((res) => {
      setInstruments(res.items);
      setNote(res.note);
    }).catch(() => {});
  }, []);

  return (
    <div className="space-y-4">
      <SimulatedNotice />
      <Panel title="Live Market Watch (Simulated Stream)" subtitle="Updated periodically via FastAPI WebSocket /ws/stream">
        <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
          {quotes.map((q) => (
            <div key={q.symbol} className="rounded-xl border border-terminal-border bg-terminal-surface p-4">
              <div className="flex items-center justify-between">
                <div>
                  <div className="text-sm font-bold text-slate-100">{q.symbol}</div>
                  <div className="text-[11px] text-terminal-muted">{q.exchange} Index</div>
                </div>
                <Badge variant="simulated">{q.data_source}</Badge>
              </div>
              <div className="mt-3 text-2xl font-semibold tabular-nums">{q.ltp.toFixed(2)}</div>
              <div className={`mt-1 text-xs tabular-nums ${q.change >= 0 ? "text-emerald-400" : "text-rose-400"}`}>
                {q.change >= 0 ? "+" : ""}{q.change.toFixed(2)} ({q.change_pct.toFixed(2)}%)
              </div>
              <div className="mt-3 grid grid-cols-2 gap-2 border-t border-terminal-border pt-2 text-[11px] text-slate-400">
                <div>Bid: <span className="text-slate-200">{q.bid.toFixed(2)}</span></div>
                <div>Ask: <span className="text-slate-200">{q.ask.toFixed(2)}</span></div>
                <div>VIX Ref: <span className="text-slate-200">{q.india_vix_ref.toFixed(2)}</span></div>
                <div>Live: <span className="text-amber-300">NO</span></div>
              </div>
            </div>
          ))}
        </div>
      </Panel>

      <Panel title="Supported Instrument Registry" subtitle={note || "Extensible NSE/BSE index definitions"}>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-terminal-border text-terminal-muted">
              <tr>
                <th className="py-2 pr-3">Symbol</th>
                <th className="py-2 pr-3">Name</th>
                <th className="py-2 pr-3">Exchange</th>
                <th className="py-2 pr-3">Ref Lot Size</th>
                <th className="py-2 pr-3">Strike Step</th>
                <th className="py-2 pr-3">Tick Size</th>
                <th className="py-2">Verified?</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-terminal-border/60">
              {instruments.map((inst) => (
                <tr key={inst.symbol}>
                  <td className="py-2 pr-3 font-semibold">{inst.symbol}</td>
                  <td className="py-2 pr-3 text-slate-300">{inst.display_name}</td>
                  <td className="py-2 pr-3">{inst.exchange}</td>
                  <td className="py-2 pr-3 tabular-nums">{inst.lot_size}</td>
                  <td className="py-2 pr-3 tabular-nums">{inst.strike_step}</td>
                  <td className="py-2 pr-3 tabular-nums">{inst.tick_size}</td>
                  <td className="py-2"><Badge variant={inst.lot_size_verified ? "good" : "warn"}>{inst.lot_size_verified ? "VERIFIED" : "REF DEFAULT"}</Badge></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>
    </div>
  );
}

export function ChartsScreen() {
  const [symbol, setSymbol] = useState("NIFTY");
  const [timeframe, setTimeframe] = useState("5m");
  const [candles, setCandles] = useState<CandlePoint[]>([]);
  const [overlays, setOverlays] = useState<CandleOverlays | undefined>(undefined);
  const [showEma, setShowEma] = useState(true);
  const [showVwap, setShowVwap] = useState(true);
  const [showBb, setShowBb] = useState(false);
  const [disclaimer, setDisclaimer] = useState("");

  useEffect(() => {
    api.getCandles(symbol, timeframe).then((res) => {
      setCandles(res.candles);
      setOverlays(res.overlays);
      setDisclaimer(res.disclaimer);
    }).catch(() => {});
  }, [symbol, timeframe]);

  return (
    <div className="space-y-4">
      <SimulatedNotice text={disclaimer || undefined} />
      <Panel
        title={`Candlestick Chart — ${symbol} (${timeframe})`}
        subtitle="TradingView Lightweight Charts with causal EMA9 / EMA21 / VWAP / Bollinger Bands overlays"
        right={
          <div className="flex flex-wrap items-center gap-2">
            {(["NIFTY", "BANKNIFTY", "SENSEX"] as const).map((s) => (
              <button
                key={s}
                onClick={() => setSymbol(s)}
                className={`rounded-md px-2.5 py-1 text-xs font-medium ${symbol === s ? "bg-sky-500 text-slate-950" : "border border-terminal-border bg-terminal-surface text-slate-300"}`}
              >
                {s}
              </button>
            ))}
            <select
              value={timeframe}
              onChange={(e) => setTimeframe(e.target.value)}
              className="rounded-md border border-terminal-border bg-terminal-surface px-2 py-1 text-xs text-slate-200"
            >
              {["1m", "3m", "5m", "15m", "30m", "1h"].map((tf) => (
                <option key={tf} value={tf}>{tf}</option>
              ))}
            </select>
            <button onClick={() => setShowEma((v) => !v)} className={`rounded-md border px-2 py-1 text-[11px] ${showEma ? "border-sky-500/60 bg-sky-500/15 text-sky-300" : "border-terminal-border text-slate-400"}`}>EMA 9/21</button>
            <button onClick={() => setShowVwap((v) => !v)} className={`rounded-md border px-2 py-1 text-[11px] ${showVwap ? "border-violet-500/60 bg-violet-500/15 text-violet-300" : "border-terminal-border text-slate-400"}`}>VWAP</button>
            <button onClick={() => setShowBb((v) => !v)} className={`rounded-md border px-2 py-1 text-[11px] ${showBb ? "border-slate-400 bg-slate-700/40 text-slate-200" : "border-terminal-border text-slate-400"}`}>BB</button>
          </div>
        }
      >
        {candles.length > 0 ? (
          <CandlestickChart data={candles} overlays={overlays} showEma={showEma} showVwap={showVwap} showBb={showBb} height={420} />
        ) : (
          <EmptyState title="Loading chart..." description="Fetching simulated candle series." />
        )}
      </Panel>
    </div>
  );
}

export function OptionChainScreen() {
  const [symbol, setSymbol] = useState("NIFTY");
  const [chain, setChain] = useState<OptionChainResponse | null>(null);

  useEffect(() => {
    api.getOptionChain(symbol).then(setChain).catch(() => {});
  }, [symbol]);

  const maxOi = Math.max(
    1,
    ...(chain?.rows.flatMap((r) => [r.ce.oi, r.pe.oi]) ?? [1]),
  );

  return (
    <div className="space-y-4">
      <SimulatedNotice text={chain?.disclaimer} />
      {chain?.analytics && (
        <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
          <KpiCard label="PCR (OI)" value={String(chain.analytics.pcr_oi)} sub="Put OI / Call OI" />
          <KpiCard label="PCR (Volume)" value={String(chain.analytics.pcr_volume)} sub="Put Vol / Call Vol" />
          <KpiCard label="Max Pain (SIM)" value={String(chain.analytics.max_pain ?? "N/A")} tone="info" />
          <KpiCard label="Call OI Wall" value={String(chain.analytics.call_oi_wall ?? "N/A")} sub="Highest CE OI strike" tone="bad" />
          <KpiCard label="Put OI Wall" value={String(chain.analytics.put_oi_wall ?? "N/A")} sub="Highest PE OI strike" tone="good" />
        </div>
      )}
      <Panel
        title={`Option Chain & OI Profile — ${symbol}`}
        subtitle={chain ? `Spot: ${chain.spot_price.toFixed(2)} • ATM: ${chain.atm_strike} • Expiry (ref): ${chain.expiry_date}` : "Loading simulated option chain..."}
        right={
          <div className="flex gap-2">
            {(["NIFTY", "BANKNIFTY", "SENSEX"] as const).map((s) => (
              <button
                key={s}
                onClick={() => setSymbol(s)}
                className={`rounded-md px-2.5 py-1 text-xs font-medium ${symbol === s ? "bg-sky-500 text-slate-950" : "border border-terminal-border bg-terminal-surface text-slate-300"}`}
              >
                {s}
              </button>
            ))}
          </div>
        }
      >
        <div className="overflow-x-auto">
          <table className="w-full min-w-[960px] text-right text-[11px] tabular-nums">
            <thead className="border-b border-terminal-border text-terminal-muted">
              <tr>
                <th className="py-2 pr-2 text-left">CE OI Bar</th>
                <th className="py-2 pr-2">CE OI</th>
                <th className="py-2 pr-2">CE IV</th>
                <th className="py-2 pr-2">CE Δ / Θ</th>
                <th className="py-2 pr-2">CE LTP</th>
                <th className="bg-slate-800/70 px-3 py-2 text-center text-sky-300">STRIKE</th>
                <th className="py-2 pl-2">PE LTP</th>
                <th className="py-2 pl-2">PE Δ / Θ</th>
                <th className="py-2 pl-2">PE IV</th>
                <th className="py-2 pl-2">PE OI</th>
                <th className="py-2 pl-2 text-left">PE OI Bar</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-terminal-border/60">
              {chain?.rows.map((row) => (
                <tr key={row.strike} className={row.is_atm ? "bg-sky-500/10" : "hover:bg-slate-800/30"}>
                  <td className="w-24 py-2 pr-2">
                    <div className="h-2 w-full rounded bg-slate-800">
                      <div className="h-2 rounded bg-rose-500/80" style={{ width: `${Math.round((row.ce.oi / maxOi) * 100)}%` }} />
                    </div>
                  </td>
                  <td className="py-2 pr-2 text-slate-300">{row.ce.oi.toLocaleString("en-IN")}</td>
                  <td className="py-2 pr-2 text-slate-400">{row.ce.iv.toFixed(1)}%</td>
                  <td className="py-2 pr-2 text-emerald-300">{row.ce.delta.toFixed(2)} / {row.ce.theta.toFixed(1)}</td>
                  <td className="py-2 pr-2 font-semibold text-emerald-400">{row.ce.ltp.toFixed(2)}</td>
                  <td className="bg-slate-800/50 px-3 py-2 text-center font-bold text-slate-100">
                    {row.strike} {row.is_atm && <span className="ml-1 text-[9px] text-sky-300">ATM</span>}
                  </td>
                  <td className="py-2 pl-2 font-semibold text-rose-400">{row.pe.ltp.toFixed(2)}</td>
                  <td className="py-2 pl-2 text-rose-300">{row.pe.delta.toFixed(2)} / {row.pe.theta.toFixed(1)}</td>
                  <td className="py-2 pl-2 text-slate-400">{row.pe.iv.toFixed(1)}%</td>
                  <td className="py-2 pl-2 text-slate-300">{row.pe.oi.toLocaleString("en-IN")}</td>
                  <td className="w-24 py-2 pl-2">
                    <div className="h-2 w-full rounded bg-slate-800">
                      <div className="h-2 rounded bg-emerald-500/80" style={{ width: `${Math.round((row.pe.oi / maxOi) * 100)}%` }} />
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>
    </div>
  );
}
