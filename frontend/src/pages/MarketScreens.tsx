import { useEffect, useState } from "react";
import { api } from "../lib/api";
import type {
  CandleOverlays,
  CandlePoint,
  LivePaperSnapshot,
  OptionChainResponse,
  OverviewData,
  ScreenId,
  StatusCardsResponse,
  TradingMode,
  WatchQuote,
} from "../types/api";
import { CandlestickChart } from "../components/CandlestickChart";
import { LiveActivityPanel } from "../components/LiveActivityPanel";
import { LivePaperTradingPanel } from "../components/LivePaperTradingPanel";
import { Badge, DataStatusBadge, EmptyState, formatINR, KpiCard, Panel, SimulatedNotice } from "../components/ui";

function fmtNum(v: number | null | undefined, digits = 2): string {
  if (v === null || v === undefined || Number.isNaN(v)) return "—";
  return v.toFixed(digits);
}

function fmtInt(v: number | null | undefined): string {
  if (v === null || v === undefined || Number.isNaN(v)) return "—";
  return v.toLocaleString("en-IN");
}

function fmtTs(ts: string | null | undefined): string {
  if (!ts) return "—";
  try {
    return new Date(ts).toLocaleString("en-IN", { timeZone: "Asia/Kolkata", hour12: false });
  } catch {
    return ts;
  }
}

export function OverviewScreen({
  overview,
  livePaper,
  selectedMode,
  onSelectMode,
  onRefresh,
  quotes,
  statusCards,
  onNavigate,
}: {
  overview: OverviewData | null;
  livePaper: LivePaperSnapshot | null;
  selectedMode: TradingMode;
  onSelectMode: (m: TradingMode) => void;
  onRefresh: () => void;
  quotes: WatchQuote[];
  statusCards: StatusCardsResponse | null;
  onNavigate: (s: ScreenId) => void;
}) {
  if (!overview) {
    return <Panel title="Overview Dashboard">Loading platform telemetry...</Panel>;
  }
  const c = overview.cards;
  // Sync top KPI cards directly with live WebSocket-pushed `livePaper.summary` so ZERO lag/drift ever occurs!
  const lps = livePaper && livePaper.mode === selectedMode ? livePaper.summary : null;
  const dispCapital = lps ? lps.current_capital : c.current_capital;
  const dispStart = lps ? lps.starting_capital : c.starting_capital;
  const dispTodayPnl = lps ? lps.todays_pnl : c.todays_pnl;
  const dispTotalPnl = lps ? lps.total_net_pnl : c.total_pnl;
  const dispAvailable = lps ? lps.available_capital : c.available_balance;
  const dispDeployed = lps ? lps.invested_capital : c.deployed_capital;
  const dispActive = lps ? lps.open_positions : c.active_positions;
  const dispTotalTrades = lps ? lps.total_trades : c.total_trades;
  const dispWins = lps ? lps.winning_trades : (c.winning_trades ?? 0);
  const dispLosses = lps ? lps.losing_trades : (c.losing_trades ?? 0);
  const dispWr = lps ? lps.win_rate_pct : c.win_rate_pct;
  const dispDd = lps ? lps.max_drawdown_pct : c.max_drawdown_pct;
  const dispNetPf = lps ? lps.net_profit_factor : c.profit_factor;
  const dispGrossPf = lps ? lps.gross_profit_factor : c.gross_profit_factor;
  const opt = statusCards?.option_snapshot;
  const wsH = statusCards?.websocket_health;
  const idxStatus = statusCards?.overall_status ?? c.data_freshness.label;

  return (
    <div className="space-y-4">
      <SimulatedNotice
        status={idxStatus}
        text={
          idxStatus === "VERIFIED LIVE"
            ? "Authenticated Upstox V3 WebSocket feed active. Real orders remain strictly disabled (LIVE_TRADING_ENABLED=false)."
            : idxStatus === "DELAYED"
              ? "Connected to Upstox V3 WebSocket. Market is closed (IST) — showing last verified exchange print. Auto-switches to VERIFIED LIVE at 09:15 IST. Real orders remain strictly disabled (LIVE_TRADING_ENABLED=false)."
              : "Fake, static, cached, and synthetic market prices have been removed. Configure UPSTOX_ANALYTICS_TOKEN in environment variables for verified real-time Upstox V3 data. Real orders remain strictly disabled (LIVE_TRADING_ENABLED=false)."
        }
      />

      {/* Separate Verified Market Data Cards (Section 6) */}
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-5">
        {([
          { key: "NIFTY", label: "NIFTY 50 Spot", rec: statusCards?.nifty },
          { key: "BANKNIFTY", label: "BANK NIFTY Spot", rec: statusCards?.banknifty },
          { key: "SENSEX", label: "SENSEX Spot", rec: statusCards?.sensex },
          { key: "INDIAVIX", label: "India VIX", rec: statusCards?.india_vix },
        ] as const).map(({ key, label, rec }) => (
          <div key={key} className="rounded-xl border border-terminal-border bg-terminal-card p-3.5">
            <div className="flex items-center justify-between gap-2">
              <div className="text-[11px] font-medium uppercase tracking-wider text-terminal-muted">{label}</div>
              <DataStatusBadge status={rec?.status ?? "DATA UNAVAILABLE"} />
            </div>
            <div className="mt-2 text-lg font-semibold tabular-nums text-slate-100">{fmtNum(rec?.ltp)}</div>
            <div className="mt-1 text-[10px] text-slate-400">
              Exch TS: {fmtTs(rec?.exchange_timestamp)}
              {rec?.data_age_seconds !== null && rec?.data_age_seconds !== undefined ? ` (${rec.data_age_seconds.toFixed(1)}s)` : ""}
            </div>
          </div>
        ))}

        <div className="rounded-xl border border-terminal-border bg-terminal-card p-3.5">
          <div className="flex items-center justify-between gap-2">
            <div className="text-[11px] font-medium uppercase tracking-wider text-terminal-muted">Upstox V3 WS Health</div>
            <Badge variant={wsH?.connected ? "paper" : "bad"}>
              {wsH?.connected ? "CONNECTED" : (wsH?.token_configured ? "DISCONNECTED" : "DATA UNAVAILABLE")}
            </Badge>
          </div>
          <div className="mt-2 text-sm font-semibold text-slate-100">{wsH?.state ?? "CREDENTIALS_REQUIRED"}</div>
          <div className="mt-1 text-[10px] text-slate-400">
            Feed: {idxStatus} • Reconnects: {wsH?.reconnect_attempts ?? 0} • Dup drop: {wsH?.duplicate_ticks_rejected ?? 0}
          </div>
        </div>
      </div>

      {/* Actual Option Premium, Spread, OI, PCR & Last Exchange Update */}
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-5">
        <KpiCard
          label="Actual Option Premium"
          value={opt?.actual_option_premium !== null && opt?.actual_option_premium !== undefined ? `₹${opt.actual_option_premium.toFixed(2)}` : "—"}
          sub={opt?.message ?? `${opt?.symbol ?? "NIFTY"} ATM ${opt?.atm_strike ?? "—"} CE (${opt?.expiry_date ?? "—"})`}
          tone={opt?.actual_option_premium ? "info" : "warn"}
        />
        <KpiCard
          label="Bid / Ask Spread"
          value={opt?.spread !== null && opt?.spread !== undefined ? `₹${opt.spread.toFixed(2)}` : "—"}
          sub={`Bid ${fmtNum(opt?.bid)} / Ask ${fmtNum(opt?.ask)}`}
        />
        <KpiCard
          label="Open Interest (ATM CE)"
          value={fmtInt(opt?.open_interest)}
          sub={opt?.status ?? "DATA UNAVAILABLE"}
        />
        <KpiCard
          label="PCR (Same Expiry)"
          value={opt?.pcr_oi !== null && opt?.pcr_oi !== undefined ? String(opt.pcr_oi) : "—"}
          sub={opt?.pcr_consistent_expiry ? `Expiry: ${opt.expiry_date}` : "NO VERIFIED OPTION DATA"}
        />
        <KpiCard
          label="Last Exchange Update"
          value={fmtTs(statusCards?.last_exchange_update_ist)}
          sub={`Provider: ${c.data_freshness.data_provider ?? "NONE"}`}
        />
      </div>

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
        <KpiCard label="Current Capital" value={formatINR(dispCapital)} sub={`${selectedMode} • Start: ${formatINR(dispStart)}`} tone="info" />
        <KpiCard label="Today's P&L" value={formatINR(dispTodayPnl)} sub="Realized + est. unrealized" tone={dispTodayPnl >= 0 ? "good" : "bad"} />
        <KpiCard label="Total P&L" value={formatINR(dispTotalPnl)} sub={`${dispTotalTrades} closed • ${dispActive} open`} tone={dispTotalPnl >= 0 ? "good" : "bad"} />
        <KpiCard label="Available Balance" value={formatINR(dispAvailable)} sub={`Deployed: ${formatINR(dispDeployed)}`} />
        <KpiCard label="Active Positions" value={String(dispActive)} sub={`Max allowed: ${overview.risk_config.max_simultaneous_positions}`} />
        <KpiCard label="Win Rate" value={dispWr !== null ? `${dispWr}%` : "N/A"} sub={`${dispWins}W / ${dispLosses}L`} />
        <KpiCard label="Maximum Drawdown" value={dispDd !== null ? `${dispDd}%` : "N/A"} sub={`Mode: ${selectedMode}`} />
        <KpiCard
          label="Profit Factor (Net)"
          value={dispNetPf !== null ? String(dispNetPf) : "N/A"}
          sub={`Gross PF: ${dispGrossPf !== null && dispGrossPf !== undefined ? dispGrossPf : "N/A"}`}
        />
        <KpiCard label="Market Status" value={c.market_status.status} sub={c.market_status.session_hours} tone={c.market_status.is_open ? "good" : "warn"} />
        <KpiCard label="Broker Connection" value={c.broker_connection_status.split(" ")[0]} sub={c.broker_connection_status} tone={wsH?.connected ? "good" : "warn"} />
        <KpiCard label="Data Freshness" value={c.data_freshness.label} sub={`Age: ${c.data_freshness.staleness_seconds !== null ? `${c.data_freshness.staleness_seconds}s` : "N/A"}`} tone={c.data_freshness.is_live_data ? "good" : c.data_freshness.label === "DELAYED" ? "info" : "bad"} />
        <KpiCard label="Operating Mode" value={c.operating_mode} sub={c.kill_switch_active ? "Emergency halt engaged" : "Live trading locked OFF"} tone={c.kill_switch_active ? "bad" : "info"} />
      </div>

      {/* Real-Time LIVE PAPER TRADING Section (all 4 subsections + 20 open-trade fields) */}
      <LivePaperTradingPanel
        snapshot={livePaper}
        selectedMode={selectedMode}
        onSelectMode={onSelectMode}
        onRefresh={onRefresh}
        compact
      />

      {/* Complete Live Market, Strategy Evaluations & Trade Pipeline Visibility */}
      <LiveActivityPanel selectedMode={selectedMode} />

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        <Panel
          title="Verified Index Feed"
          subtitle="NIFTY 50, BANK NIFTY, SENSEX & India VIX (Upstox Read-Only V3)"
          right={<button onClick={() => onNavigate("market-watch")} className="text-xs text-sky-400 hover:underline">Open Market Watch</button>}
          className="lg:col-span-2"
        >
          <div className="overflow-x-auto">
            <table className="w-full min-w-[560px] text-left text-xs">
              <thead className="border-b border-terminal-border text-terminal-muted">
                <tr>
                  <th className="py-2 pr-3">Symbol</th>
                  <th className="py-2 pr-3">Provider</th>
                  <th className="py-2 pr-3">LTP</th>
                  <th className="py-2 pr-3">Bid / Ask</th>
                  <th className="py-2 pr-3">Exch TS (IST)</th>
                  <th className="py-2 pr-3">Age</th>
                  <th className="py-2">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-terminal-border/60">
                {quotes.map((q) => (
                  <tr key={q.symbol}>
                    <td className="py-2.5 pr-3 font-semibold text-slate-100">{q.symbol}</td>
                    <td className="py-2.5 pr-3 text-slate-400">{q.data_provider}</td>
                    <td className="py-2.5 pr-3 tabular-nums font-medium">{fmtNum(q.ltp)}</td>
                    <td className="py-2.5 pr-3 tabular-nums text-slate-300">{fmtNum(q.bid)} / {fmtNum(q.ask)}</td>
                    <td className="py-2.5 pr-3 text-[11px] text-slate-400">{fmtTs(q.exchange_timestamp)}</td>
                    <td className="py-2.5 pr-3 tabular-nums text-slate-400">{q.data_age_seconds !== null ? `${q.data_age_seconds.toFixed(1)}s` : "—"}</td>
                    <td className="py-2.5"><DataStatusBadge status={q.status} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Panel>

        <Panel
          title={`Risk Guard Snapshot (${selectedMode})`}
          subtitle={selectedMode === "PAPER_RESEARCH" ? "Unrestricted research policy (LIVE still hard-locked)" : "Active capital protection policy"}
          right={<button onClick={() => onNavigate("risk")} className="text-xs text-sky-400 hover:underline">Manage Risk</button>}
        >
          <dl className="space-y-2 text-xs">
            <div className="flex justify-between">
              <dt className="text-terminal-muted">Max Risk / Trade</dt>
              <dd className="font-semibold tabular-nums">
                {overview.risk_config.max_risk_per_trade_inr !== null ? formatINR(overview.risk_config.max_risk_per_trade_inr) : <Badge variant="simulated">DISABLED</Badge>}
              </dd>
            </div>
            <div className="flex justify-between">
              <dt className="text-terminal-muted">Max Daily Loss</dt>
              <dd className="font-semibold tabular-nums">
                {overview.risk_config.max_daily_loss_inr !== null ? formatINR(overview.risk_config.max_daily_loss_inr) : <Badge variant="simulated">DISABLED</Badge>}
              </dd>
            </div>
            <div className="flex justify-between">
              <dt className="text-terminal-muted">Max Trades / Day</dt>
              <dd className="font-semibold tabular-nums">
                {overview.risk_config.max_trades_per_day !== null ? overview.risk_config.max_trades_per_day : <Badge variant="paper">UNLIMITED</Badge>}
              </dd>
            </div>
            <div className="flex justify-between">
              <dt className="text-terminal-muted">Max Open Positions</dt>
              <dd className="font-semibold tabular-nums">{overview.risk_config.max_simultaneous_positions}</dd>
            </div>
            <div className="flex justify-between"><dt className="text-terminal-muted">Options Buying Only</dt><dd><Badge variant="good">ENFORCED</Badge></dd></div>
            <div className="flex justify-between"><dt className="text-terminal-muted">Auto Square-off (IST)</dt><dd className="font-semibold tabular-nums">{overview.risk_config.intraday_squareoff_time_ist}</dd></div>
            <div className="flex justify-between"><dt className="text-terminal-muted">Kill Switch</dt><dd><Badge variant={overview.risk_config.kill_switch_active ? "bad" : "good"}>{overview.risk_config.kill_switch_active ? "ACTIVE" : "READY"}</Badge></dd></div>
          </dl>
        </Panel>
      </div>
    </div>
  );
}

export function MarketWatchScreen({ quotes }: { quotes: WatchQuote[] }) {
  const [instruments, setInstruments] = useState<Array<{ symbol: string; instrument_key?: string | null; display_name: string; exchange: string; lot_size: number; tick_size: number; strike_step: number; lot_size_verified: boolean; verified_from_master?: boolean }>>([]);
  const [note, setNote] = useState("");

  useEffect(() => {
    api.getInstruments().then((res) => {
      setInstruments(res.items);
      setNote(res.note);
    }).catch(() => {});
  }, []);

  return (
    <div className="space-y-4">
      <SimulatedNotice
        status={quotes[0]?.status ?? "DATA UNAVAILABLE"}
        text="Live Market Watch displays strictly authenticated Upstox V3 WebSocket records. No static, cached, or synthetic fallback quotes exist."
      />
      <Panel title="Market Watch (Upstox Read-Only WebSocket V3)" subtitle="Updated via FastAPI WebSocket /ws/stream">
        <div className="grid grid-cols-1 gap-3 md:grid-cols-2 lg:grid-cols-4">
          {quotes.map((q) => (
            <div key={q.symbol} className="rounded-xl border border-terminal-border bg-terminal-surface p-4">
              <div className="flex items-center justify-between gap-2">
                <div>
                  <div className="text-sm font-bold text-slate-100">{q.symbol}</div>
                  <div className="text-[11px] text-terminal-muted">{q.instrument_key ?? q.exchange}</div>
                </div>
                <DataStatusBadge status={q.status} />
              </div>
              <div className="mt-3 text-2xl font-semibold tabular-nums">{fmtNum(q.ltp)}</div>
              <div className="mt-1 text-xs tabular-nums text-slate-400">
                {q.change !== null ? `${q.change >= 0 ? "+" : ""}${q.change.toFixed(2)} (${fmtNum(q.change_pct)}%)` : (q.reason ?? "No verified ticks")}
              </div>
              <div className="mt-3 grid grid-cols-2 gap-2 border-t border-terminal-border pt-2 text-[11px] text-slate-400">
                <div>Bid: <span className="text-slate-200">{fmtNum(q.bid)}</span></div>
                <div>Ask: <span className="text-slate-200">{fmtNum(q.ask)}</span></div>
                <div>Provider: <span className="text-slate-200">{q.data_provider}</span></div>
                <div>Age: <span className="text-slate-200">{q.data_age_seconds !== null ? `${q.data_age_seconds.toFixed(1)}s` : "—"}</span></div>
                <div className="col-span-2">Exch TS: <span className="text-slate-200">{fmtTs(q.exchange_timestamp)}</span></div>
              </div>
            </div>
          ))}
        </div>
      </Panel>

      <Panel title="Supported Instrument Registry" subtitle={note}>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-terminal-border text-terminal-muted">
              <tr>
                <th className="py-2 pr-3">Symbol</th>
                <th className="py-2 pr-3">Upstox Instrument Key</th>
                <th className="py-2 pr-3">Exchange</th>
                <th className="py-2 pr-3">Lot Size</th>
                <th className="py-2 pr-3">Strike Step</th>
                <th className="py-2 pr-3">Tick Size</th>
                <th className="py-2">Master Verified?</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-terminal-border/60">
              {instruments.map((inst) => (
                <tr key={inst.symbol}>
                  <td className="py-2 pr-3 font-semibold">{inst.symbol}</td>
                  <td className="py-2 pr-3 font-mono text-[11px] text-sky-300">{inst.instrument_key ?? "—"}</td>
                  <td className="py-2 pr-3">{inst.exchange}</td>
                  <td className="py-2 pr-3 tabular-nums">{inst.lot_size}</td>
                  <td className="py-2 pr-3 tabular-nums">{inst.strike_step}</td>
                  <td className="py-2 pr-3 tabular-nums">{inst.tick_size}</td>
                  <td className="py-2">
                    <Badge variant={inst.verified_from_master ? "good" : "warn"}>
                      {inst.verified_from_master ? "MASTER VERIFIED" : "PENDING TOKEN"}
                    </Badge>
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

export function ChartsScreen() {
  const [symbol, setSymbol] = useState("NIFTY");
  const [timeframe, setTimeframe] = useState("5m");
  const [candles, setCandles] = useState<CandlePoint[]>([]);
  const [overlays, setOverlays] = useState<CandleOverlays | undefined>(undefined);
  const [status, setStatus] = useState("DATA UNAVAILABLE");
  const [showEma, setShowEma] = useState(true);
  const [showVwap, setShowVwap] = useState(true);
  const [showBb, setShowBb] = useState(false);
  const [disclaimer, setDisclaimer] = useState("");
  const [indicators, setIndicators] = useState<Record<string, number | string | null> | null>(null);

  useEffect(() => {
    api.getCandles(symbol, timeframe).then((res) => {
      setCandles(res.candles);
      setOverlays(res.overlays ?? undefined);
      setStatus(res.status || res.data_source);
      setDisclaimer(res.disclaimer);
      setIndicators(res.indicators ?? null);
    }).catch((err: Error) => {
      setCandles([]);
      setOverlays(undefined);
      setStatus("DISCONNECTED");
      setDisclaimer(err.message);
    });
  }, [symbol, timeframe]);

  return (
    <div className="space-y-4">
      <SimulatedNotice status={status} text={disclaimer || undefined} />
      {indicators && (
        <div className="grid grid-cols-2 gap-2 text-xs md:grid-cols-6">
          <KpiCard label="VWAP" value={fmtNum(indicators.vwap as number | null)} />
          <KpiCard label="RSI (14)" value={fmtNum(indicators.rsi14 as number | null)} />
          <KpiCard label="EMA 9 / 21" value={`${fmtNum(indicators.ema9 as number | null)} / ${fmtNum(indicators.ema21 as number | null)}`} />
          <KpiCard label="MACD / Sig" value={`${fmtNum(indicators.macd as number | null)} / ${fmtNum(indicators.macd_signal as number | null)}`} />
          <KpiCard label="ATR (14)" value={fmtNum(indicators.atr14 as number | null)} />
          <KpiCard label="S / R (20)" value={`${fmtNum(indicators.support as number | null)} / ${fmtNum(indicators.resistance as number | null)}`} />
        </div>
      )}
      <Panel
        title={`Candlestick Chart — ${symbol} (${timeframe})`}
        subtitle="Verified Upstox V3 OHLC candles with causal EMA9 / EMA21 / VWAP / Bollinger Bands overlays"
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
          <EmptyState
            title="DATA UNAVAILABLE — No Verified Candles"
            description={disclaimer || "Configure UPSTOX_ANALYTICS_TOKEN to stream official Upstox V3 OHLC candles. Synthetic fallback candles have been removed."}
          />
        )}
      </Panel>
    </div>
  );
}

export function OptionChainScreen() {
  const [symbol, setSymbol] = useState("NIFTY");
  const [chain, setChain] = useState<OptionChainResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [errorMsg, setErrorMsg] = useState("");

  useEffect(() => {
    let active = true;
    setLoading(true);
    setErrorMsg("");
    api.getOptionChain(symbol).then((res) => {
      if (active) setChain(res);
    }).catch((err: Error) => {
      if (active) {
        setChain(null);
        setErrorMsg(err.message);
      }
    }).finally(() => {
      if (active) setLoading(false);
    });
    return () => { active = false; };
  }, [symbol]);

  const maxOi = Math.max(
    1,
    ...(chain?.rows.flatMap((r) => [r.ce.oi ?? 0, r.pe.oi ?? 0]) ?? [1]),
  );

  return (
    <div className="space-y-4">
      {!loading && (
        <SimulatedNotice status={chain?.status ?? "DATA UNAVAILABLE"} text={chain?.disclaimer || errorMsg || "NO VERIFIED OPTION DATA – NO TRADE"} />
      )}
      {chain?.analytics && (
        <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
          <KpiCard label="PCR (OI)" value={String(chain.analytics.pcr_oi ?? "—")} sub={chain.analytics.consistent_expiry ? `Expiry: ${chain.analytics.expiry_date}` : "Inconsistent expiry"} />
          <KpiCard label="PCR (Volume)" value={String(chain.analytics.pcr_volume ?? "—")} sub="Put Vol / Call Vol" />
          <KpiCard label="Max Pain" value={String(chain.analytics.max_pain ?? "—")} tone="info" />
          <KpiCard label="Call OI Wall" value={String(chain.analytics.call_oi_wall ?? "—")} sub="Highest CE OI strike" tone="bad" />
          <KpiCard label="Put OI Wall" value={String(chain.analytics.put_oi_wall ?? "—")} sub="Highest PE OI strike" tone="good" />
        </div>
      )}
      <Panel
        title={`Option Chain & OI Profile — ${symbol}`}
        subtitle={
          chain && chain.rows.length > 0
            ? `Spot: ${fmtNum(chain.spot_price)} • ATM: ${chain.atm_strike ?? "—"} • Expiry: ${chain.expiry_date ?? "—"} • Provider: ${chain.data_provider ?? "—"}`
            : "NO VERIFIED OPTION DATA – NO TRADE"
        }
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
        {loading ? (
          <EmptyState
            title={`Loading ${symbol} option chain...`}
            description="Fetching official Upstox V2 option chain snapshot (actual LTP, bid/ask, OI, IV & Greeks)."
          />
        ) : !chain || chain.rows.length === 0 ? (
          <EmptyState
            title="NO VERIFIED OPTION DATA – NO TRADE"
            description="Synthetic option chains and Black-Scholes proxy prices have been removed from production. Configure UPSTOX_ANALYTICS_TOKEN to load live Upstox V2 option chain quotes (actual LTP, bid/ask, OI, IV & Greeks)."
          />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[960px] text-right text-[11px] tabular-nums">
              <thead className="border-b border-terminal-border text-terminal-muted">
                <tr>
                  <th className="py-2 pr-2 text-left">CE OI Bar</th>
                  <th className="py-2 pr-2">CE OI</th>
                  <th className="py-2 pr-2">CE IV</th>
                  <th className="py-2 pr-2">CE Δ / Θ</th>
                  <th className="py-2 pr-2">CE Bid/Ask</th>
                  <th className="py-2 pr-2">CE LTP</th>
                  <th className="bg-slate-800/70 px-3 py-2 text-center text-sky-300">STRIKE</th>
                  <th className="py-2 pl-2">PE LTP</th>
                  <th className="py-2 pl-2">PE Bid/Ask</th>
                  <th className="py-2 pl-2">PE Δ / Θ</th>
                  <th className="py-2 pl-2">PE IV</th>
                  <th className="py-2 pl-2">PE OI</th>
                  <th className="py-2 pl-2 text-left">PE OI Bar</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-terminal-border/60">
                {chain.rows.map((row) => (
                  <tr key={row.strike} className={row.is_atm ? "bg-sky-500/10" : "hover:bg-slate-800/30"}>
                    <td className="w-20 py-2 pr-2">
                      <div className="h-2 w-full rounded bg-slate-800">
                        <div className="h-2 rounded bg-rose-500/80" style={{ width: `${Math.round(((row.ce.oi ?? 0) / maxOi) * 100)}%` }} />
                      </div>
                    </td>
                    <td className="py-2 pr-2 text-slate-300">{fmtInt(row.ce.oi)}</td>
                    <td className="py-2 pr-2 text-slate-400">{row.ce.iv !== null ? `${row.ce.iv.toFixed(1)}%` : "—"}</td>
                    <td className="py-2 pr-2 text-emerald-300">{fmtNum(row.ce.delta)} / {fmtNum(row.ce.theta, 1)}</td>
                    <td className="py-2 pr-2 text-slate-400">{fmtNum(row.ce.bid)}/{fmtNum(row.ce.ask)}</td>
                    <td className="py-2 pr-2 font-semibold text-emerald-400">{fmtNum(row.ce.ltp)}</td>
                    <td className="bg-slate-800/50 px-3 py-2 text-center font-bold text-slate-100">
                      {row.strike} {row.is_atm && <span className="ml-1 text-[9px] text-sky-300">ATM</span>}
                    </td>
                    <td className="py-2 pl-2 font-semibold text-rose-400">{fmtNum(row.pe.ltp)}</td>
                    <td className="py-2 pl-2 text-slate-400">{fmtNum(row.pe.bid)}/{fmtNum(row.pe.ask)}</td>
                    <td className="py-2 pl-2 text-rose-300">{fmtNum(row.pe.delta)} / {fmtNum(row.pe.theta, 1)}</td>
                    <td className="py-2 pl-2 text-slate-400">{row.pe.iv !== null ? `${row.pe.iv.toFixed(1)}%` : "—"}</td>
                    <td className="py-2 pl-2 text-slate-300">{fmtInt(row.pe.oi)}</td>
                    <td className="w-20 py-2 pl-2">
                      <div className="h-2 w-full rounded bg-slate-800">
                        <div className="h-2 rounded bg-emerald-500/80" style={{ width: `${Math.round(((row.pe.oi ?? 0) / maxOi) * 100)}%` }} />
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>
    </div>
  );
}
