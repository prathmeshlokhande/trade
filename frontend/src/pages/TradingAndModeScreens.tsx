import { useEffect, useState } from "react";
import { api, safeFetchJson } from "../lib/api";
import type { HealthDetailResponse, LivePaperSnapshot, LiveReadiness, StrategyItem, TradingMode } from "../types/api";
import { LiveActivityPanel } from "../components/LiveActivityPanel";
import { LivePaperTradingPanel } from "../components/LivePaperTradingPanel";
import { Badge, EmptyState, Panel } from "../components/ui";

export function SignalsScreen() {
  const [note, setNote] = useState("");
  const [items, setItems] = useState<Array<Record<string, unknown>>>([]);
  useEffect(() => {
    api.getSignals().then((r) => { setItems(r.items); setNote(r.note); }).catch(() => {});
  }, []);
  return (
    <div className="space-y-4">
      <LiveActivityPanel selectedMode="PAPER_RESEARCH" />
      <Panel title="Persisted Signal Records" subtitle={note || "Explainable decision engine outputs"}>
        {items.length === 0 ? (
          <EmptyState
            title="No persisted signal rows yet"
            description="Live evaluations, rejections & pipeline transitions appear above automatically during market hours."
          />
        ) : (
          <pre className="text-xs">{JSON.stringify(items, null, 2)}</pre>
        )}
      </Panel>
    </div>
  );
}

export function PositionsScreen({
  selectedMode,
  livePaper,
  onSelectMode,
  onRefresh,
}: {
  selectedMode: TradingMode;
  livePaper: LivePaperSnapshot | null;
  onSelectMode: (m: TradingMode) => void;
  onRefresh: () => void;
}) {
  return (
    <LivePaperTradingPanel
      snapshot={livePaper}
      selectedMode={selectedMode}
      onSelectMode={onSelectMode}
      onRefresh={onRefresh}
    />
  );
}

export function OrdersScreen({ selectedMode }: { selectedMode: TradingMode }) {
  const [items, setItems] = useState<Array<Record<string, unknown>>>([]);
  useEffect(() => {
    api.getOrders(selectedMode).then((r) => setItems(r.items)).catch(() => {});
  }, [selectedMode]);
  return (
    <Panel title={`Order Book (${selectedMode})`} subtitle="Idempotent order ledger with partial fill and unknown-status safety tracking">
      {items.length === 0 ? (
        <EmptyState title={`No ${selectedMode} orders recorded`} description="No orders have been submitted in this isolated ledger. Live execution is strictly disabled." />
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[760px] text-left text-xs">
            <thead className="border-b border-terminal-border text-terminal-muted">
              <tr>
                <th className="py-2 pr-3">ID</th>
                <th className="py-2 pr-3">Symbol</th>
                <th className="py-2 pr-3">Side</th>
                <th className="py-2 pr-3">Qty</th>
                <th className="py-2 pr-3">Price</th>
                <th className="py-2 pr-3">SL</th>
                <th className="py-2 pr-3">Status</th>
                <th className="py-2 pr-3">Source</th>
                <th className="py-2">Created</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-terminal-border/60">
              {items.map((o) => (
                <tr key={String(o.id)}>
                  <td className="py-2 pr-3 font-mono text-[11px]">{String(o.id)}</td>
                  <td className="py-2 pr-3 font-medium whitespace-nowrap">{String(o.trading_symbol)}</td>
                  <td className="py-2 pr-3"><Badge variant="good">{String(o.side)}</Badge></td>
                  <td className="py-2 pr-3 tabular-nums">{String(o.quantity)}</td>
                  <td className="py-2 pr-3 tabular-nums">₹{Number(o.price ?? 0).toFixed(2)}</td>
                  <td className="py-2 pr-3 tabular-nums">{o.stop_loss ? `₹${Number(o.stop_loss).toFixed(2)}` : "—"}</td>
                  <td className="py-2 pr-3"><Badge>{String(o.status)}</Badge></td>
                  <td className="py-2 pr-3 text-[11px] text-slate-400">{String(o.data_source)}</td>
                  <td className="py-2 text-[11px] text-slate-400 whitespace-nowrap">{String(o.created_at).slice(0, 19).replace("T", " ")}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Panel>
  );
}

export function TradesScreen({
  selectedMode,
  livePaper,
  onSelectMode,
  onRefresh,
}: {
  selectedMode: TradingMode;
  livePaper: LivePaperSnapshot | null;
  onSelectMode: (m: TradingMode) => void;
  onRefresh: () => void;
}) {
  return (
    <LivePaperTradingPanel
      snapshot={livePaper}
      selectedMode={selectedMode}
      onSelectMode={onSelectMode}
      onRefresh={onRefresh}
    />
  );
}

export function StrategiesScreen() {
  const [items, setItems] = useState<StrategyItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [msg, setMsg] = useState("");

  const load = () => {
    setLoading(true);
    api.getStrategies()
      .then((r) => setItems(r.items))
      .catch(() => {})
      .finally(() => setLoading(false));
  };
  useEffect(load, []);

  const onToggle = async (item: StrategyItem) => {
    try {
      const res = await api.toggleStrategy(item.code, !item.is_enabled);
      setMsg(`${item.name}: ${res.is_enabled ? "enabled flag saved" : "disabled"}. ${res.note}`);
      load();
    } catch (e) {
      setMsg(e instanceof Error ? e.message : "Failed to toggle strategy.");
    }
  };

  return (
    <Panel title="Strategy Management (Sole Active Strategy)" subtitle="50 EMA Pullback + Engulfing — >/< 50 EMA trend filter + pullback + engulfing candle, swing SL, 1:1.5–1:3 R:R (all other strategies removed)">
      {msg && <div className="mb-3 rounded-lg border border-sky-500/30 bg-sky-500/10 px-3 py-2 text-xs text-sky-200">{msg}</div>}
      {loading && items.length === 0 ? (
        <EmptyState title="Loading strategy registry..." description="Fetching active strategy configuration from backend." />
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[680px] text-left text-xs">
            <thead className="border-b border-terminal-border text-terminal-muted">
              <tr>
                <th className="py-2 pr-3">#</th>
                <th className="py-2 pr-3">Strategy</th>
                <th className="py-2 pr-3">Category</th>
                <th className="py-2 pr-3">Implementation</th>
                <th className="py-2 pr-3">Parameters</th>
                <th className="py-2 text-right whitespace-nowrap">Config Flag</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-terminal-border/60">
              {items.map((s, idx) => (
                <tr key={s.code}>
                  <td className="py-2 pr-3 text-slate-400">{idx + 1}</td>
                  <td className="py-2 pr-3">
                    <div className="font-semibold text-slate-100">{s.name}</div>
                    <div className="text-[10px] text-slate-500">{s.code}</div>
                  </td>
                  <td className="py-2 pr-3 whitespace-nowrap"><Badge>{s.category}</Badge></td>
                  <td className="py-2 pr-3 whitespace-nowrap">
                    <Badge variant={s.is_implemented ? "good" : "warn"}>{s.is_implemented ? "READY" : s.status}</Badge>
                  </td>
                  <td className="max-w-[280px] break-all py-2 pr-3 font-mono text-[10px] text-slate-400">{JSON.stringify(s.parameters)}</td>
                  <td className="py-2 text-right whitespace-nowrap">
                    <button
                      onClick={() => onToggle(s)}
                      className={`rounded-md px-2.5 py-1 text-[11px] font-semibold whitespace-nowrap ${s.is_enabled ? "bg-emerald-500/20 text-emerald-300 border border-emerald-500/40" : "bg-slate-800 text-slate-300 border border-slate-700"}`}
                    >
                      {s.is_enabled ? "Enabled" : "Disabled"}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Panel>
  );
}

export function BacktestingScreen() {
  const [note, setNote] = useState("");
  const [items, setItems] = useState<Array<Record<string, unknown>>>([]);
  const [leaderboard, setLeaderboard] = useState<Array<Record<string, unknown>>>([]);
  const [csvText, setCsvText] = useState("timestamp,open,high,low,close,volume\n1700000000,100,105,99,104,500\n1700000300,104,108,103,107,600");
  const [csvReport, setCsvReport] = useState<Record<string, unknown> | null>(null);

  useEffect(() => {
    api.getBacktests().then((r) => { setItems(r.items); setNote(r.note); }).catch(() => {});
    safeFetchJson<{ items?: Array<Record<string, unknown>> }>("/api/v1/m11-m12/leaderboard").then((d) => setLeaderboard(d.items ?? [])).catch(() => {});
  }, []);

  const validateCsv = async () => {
    const res = await fetch("/api/v1/m11-m12/import-csv", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ symbol: "NIFTY", timeframe: "5m", csv_content: csvText, source_label: "USER_CSV_UNVERIFIED" }),
    });
    setCsvReport(await res.json());
  };

  return (
    <div className="space-y-4">
      <Panel title="Historical Data Import & Validation Wizard" subtitle="Detects missing, duplicate, bad OHLC, lot-size mismatches & gaps before any verified backtest runs">
        <textarea value={csvText} onChange={(e) => setCsvText(e.target.value)} rows={4} className="w-full rounded-lg border border-terminal-border bg-terminal-surface p-2.5 font-mono text-[11px] text-slate-200" />
        <div className="mt-2 flex items-center gap-3">
          <button onClick={validateCsv} className="rounded-md bg-sky-500 px-3 py-1.5 text-xs font-semibold text-slate-950 hover:bg-sky-400">Validate CSV Data</button>
          {csvReport && (
            <span className="text-xs text-slate-300">
              Valid: <b>{String(csvReport.valid_rows)}</b> | Rejected: <b>{String(csvReport.rejected_rows)}</b> | Verified Backtest Ready: <Badge variant={csvReport.ready_for_verified_backtest ? "good" : "warn"}>{csvReport.ready_for_verified_backtest ? "YES" : "NO"}</Badge>
            </span>
          )}
        </div>
      </Panel>
      <Panel title="Strategy Validation Leaderboard" subtitle="Zero fabricated profits — all strategies stay UNVALIDATED until verified historical/forward evidence exists">
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-terminal-border text-terminal-muted">
              <tr><th className="py-2 pr-3">Strategy</th><th className="py-2 pr-3">Category</th><th className="py-2 pr-3">Status</th><th className="py-2 pr-3">Verified Trades</th><th className="py-2">Expectancy</th></tr>
            </thead>
            <tbody className="divide-y divide-terminal-border/60">
              {leaderboard.map((s) => (
                <tr key={String(s.code)}>
                  <td className="py-1.5 pr-3 font-medium">{String(s.name)}</td>
                  <td className="py-1.5 pr-3 text-slate-400">{String(s.category)}</td>
                  <td className="py-1.5 pr-3"><Badge variant="warn">{String(s.validation_status)}</Badge></td>
                  <td className="py-1.5 pr-3 tabular-nums">{String(s.verified_trades)}</td>
                  <td className="py-1.5 tabular-nums">{s.expectancy_per_trade === null ? "N/A" : String(s.expectancy_per_trade)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>
      <Panel title="Backtest Runs" subtitle={note || "Event-driven historical option backtester"}>
        {items.length === 0 ? (
          <EmptyState title="No verified backtest runs yet" description="Upload verified historical option premium CSV data to run look-ahead-free backtests." />
        ) : (
          <pre className="text-xs">{JSON.stringify(items, null, 2)}</pre>
        )}
      </Panel>
    </div>
  );
}

export function PaperTradingScreen({
  mode,
  selectedMode,
  livePaper,
  onSelectMode,
  onModeChanged,
}: {
  mode: string;
  selectedMode: TradingMode;
  livePaper: LivePaperSnapshot | null;
  onSelectMode: (m: TradingMode) => void;
  onModeChanged: () => void;
}) {
  const [msg, setMsg] = useState("");
  const [demo, setDemo] = useState<Record<string, unknown> | null>(null);
  const [autoStatus, setAutoStatus] = useState<Record<string, unknown> | null>(null);
  const [research, setResearch] = useState<Record<string, unknown> | null>(null);
  const [exitCmp, setExitCmp] = useState<{ data_source?: string; entries_tested?: number; rankings?: Array<Record<string, unknown>> } | null>(null);

  const loadDemo = () => {
    safeFetchJson<Record<string, unknown>>("/api/v1/demo/dashboard").then(setDemo).catch(() => {});
    safeFetchJson<Record<string, unknown>>("/api/v1/demo/auto-status").then(setAutoStatus).catch(() => {});
    safeFetchJson<Record<string, unknown>>("/api/v1/paper-research/dashboard").then(setResearch).catch(() => {});
  };
  useEffect(() => {
    loadDemo();
    safeFetchJson<{ data_source?: string; entries_tested?: number; rankings?: Array<Record<string, unknown>> }>("/api/v1/paper-research/exit-comparison").then(setExitCmp).catch(() => {});
    const t = window.setInterval(loadDemo, 3000);
    return () => window.clearInterval(t);
  }, []);

  const switchTo = async (target: "PAPER" | "BACKTEST") => {
    try {
      const res = await api.requestModeChange(target, "Operator switched mode via Paper Trading screen");
      setMsg(res.message);
      onModeChanged();
    } catch (e) {
      setMsg(e instanceof Error ? e.message : "Failed to switch mode.");
    }
  };

  const sb = (demo?.sandbox_status as Record<string, unknown>) ?? {};
  const acc = (demo?.account as Record<string, unknown>) ?? {};
  const evalRows = (demo?.provider_evaluation as Array<Record<string, unknown>>) ?? [];
  const positions = (demo?.active_positions as Array<Record<string, unknown>>) ?? [];
  const orders = (demo?.orders as Array<Record<string, unknown>>) ?? [];
  const rejections = (autoStatus?.recent_rejections as Array<Record<string, unknown>>) ?? [];
  const rm = (research?.metrics as Record<string, unknown>) ?? {};
  const rStrats = Object.entries((research?.strategy_performance as Record<string, Record<string, unknown>>) ?? {});
  const rData = (research?.data_integrity as Record<string, unknown>) ?? {};

  return (
    <div className="space-y-4">
      <LivePaperTradingPanel
        snapshot={livePaper}
        selectedMode={selectedMode}
        onSelectMode={onSelectMode}
        onRefresh={() => {
          loadDemo();
          onModeChanged();
        }}
      />
      <Panel
        title="UNRESTRICTED PAPER RESEARCH MODE"
        subtitle="Isolated ₹25,000 ledger • Max Risk/Trade: DISABLED • Max Daily Loss: DISABLED • Trades/Day: UNLIMITED (Signal-Based) • 1 Open Max • Dynamic Exits • 15:15 IST EOD • LIVE LOCKED OFF"
        right={
          <div className="flex flex-wrap gap-2">
            <Badge variant={rData.status === "VERIFIED LIVE" ? "good" : rData.status === "DELAYED" ? "paper" : "warn"}>
              {String(rData.status ?? livePaper?.data_integrity.status ?? "DATA UNAVAILABLE")}
            </Badge>
            <Badge variant="simulated">UNRESTRICTED PAPER RESEARCH</Badge>
          </div>
        }
      >
        <div className="grid grid-cols-2 gap-2.5 text-xs md:grid-cols-6">
          <div className="rounded-lg border border-terminal-border bg-terminal-surface p-2.5"><div className="text-terminal-muted">Initial / Current</div><div className="mt-1 font-semibold">₹{Number(rm.initial_capital ?? 25000).toLocaleString("en-IN")} / <span className="text-sky-300">₹{Number(rm.current_capital ?? 25000).toLocaleString("en-IN")}</span></div></div>
          <div className="rounded-lg border border-terminal-border bg-terminal-surface p-2.5"><div className="text-terminal-muted">Today / Total / Open</div><div className="mt-1 font-semibold">{String(rm.trades_today ?? 0)} / {String(rm.total_trades ?? 0)} / {String(rm.open_positions ?? 0)}</div><div className="text-[10px] text-emerald-400">Cap: UNLIMITED</div></div>
          <div className="rounded-lg border border-terminal-border bg-terminal-surface p-2.5"><div className="text-terminal-muted">Gross Profit / Loss</div><div className="mt-1 font-semibold"><span className="text-emerald-400">₹{Number(rm.gross_profit ?? 0).toFixed(2)}</span> / <span className="text-rose-400">₹{Number(rm.gross_loss ?? 0).toFixed(2)}</span></div></div>
          <div className="rounded-lg border border-terminal-border bg-terminal-surface p-2.5"><div className="text-terminal-muted">Net Profit / Charges</div><div className="mt-1 font-semibold"><span className={Number(rm.net_profit ?? 0) >= 0 ? "text-emerald-400" : "text-rose-400"}>₹{Number(rm.net_profit ?? 0).toFixed(2)}</span> / ₹{Number(rm.total_charges_and_slippage ?? 0).toFixed(2)}</div></div>
          <div className="rounded-lg border border-terminal-border bg-terminal-surface p-2.5"><div className="text-terminal-muted">Avg Win / Loss / Net</div><div className="mt-1 font-semibold">{rm.avg_profit_per_trade !== null && rm.avg_profit_per_trade !== undefined ? `₹${Number(rm.avg_profit_per_trade).toFixed(0)}` : "N/A"} / {rm.avg_loss_per_trade !== null && rm.avg_loss_per_trade !== undefined ? `₹${Number(rm.avg_loss_per_trade).toFixed(0)}` : "N/A"} / {rm.avg_net_per_trade !== null && rm.avg_net_per_trade !== undefined ? `₹${Number(rm.avg_net_per_trade).toFixed(0)}` : "N/A"}</div></div>
          <div className="rounded-lg border border-terminal-border bg-terminal-surface p-2.5"><div className="text-terminal-muted">DD / Exp / WR / PF (Net · Gross)</div><div className="mt-1 font-semibold">{String(rm.max_drawdown_pct ?? "N/A")}% / ₹{Number(rm.worst_case_loss_exposure ?? 0).toFixed(0)} / {String(rm.win_rate_pct ?? "N/A")}% / {String(rm.net_profit_factor ?? rm.profit_factor ?? "N/A")} · {String(rm.gross_profit_factor ?? "N/A")}</div></div>
        </div>
        {rStrats.length > 0 && (
          <div className="mt-3 overflow-x-auto">
            <table className="w-full text-left text-[11px]">
              <thead className="border-b border-terminal-border text-terminal-muted"><tr><th className="py-1 pr-3">Strategy</th><th className="py-1 pr-3">Trades</th><th className="py-1 pr-3">Wins</th><th className="py-1 pr-3">Gross</th><th className="py-1 pr-3">Charges</th><th className="py-1">Net P&amp;L</th></tr></thead>
              <tbody className="divide-y divide-terminal-border/60">
                {rStrats.map(([code, st]) => (
                  <tr key={code}><td className="py-1 pr-3 font-semibold text-sky-300">{code}</td><td className="py-1 pr-3">{String(st.trades)}</td><td className="py-1 pr-3">{String(st.wins)}</td><td className="py-1 pr-3">₹{Number(st.gross_pnl).toFixed(2)}</td><td className="py-1 pr-3">₹{Number(st.charges).toFixed(2)}</td><td className="py-1 font-semibold">₹{Number(st.net_pnl).toFixed(2)}</td></tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {exitCmp?.rankings && exitCmp.rankings.length > 0 && (
          <div className="mt-3">
            <div className="mb-1 text-[11px] font-semibold text-slate-300">Dynamic Exit-Method Comparison ({String(exitCmp.entries_tested)} identical entries • {String(exitCmp.data_source)})</div>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-[11px]">
                <thead className="border-b border-terminal-border text-terminal-muted"><tr><th className="py-1 pr-3">Exit Method</th><th className="py-1 pr-3">OOS Net ₹</th><th className="py-1 pr-3">Total Net ₹</th><th className="py-1 pr-3">Charges ₹</th><th className="py-1 pr-3">Max DD%</th><th className="py-1 pr-3">Win%</th><th className="py-1">PF</th></tr></thead>
                <tbody className="divide-y divide-terminal-border/60">
                  {exitCmp.rankings.map((x) => (
                    <tr key={String(x.exit_method)}>
                      <td className="py-1 pr-3 font-semibold">{String(x.exit_method)}</td>
                      <td className={`py-1 pr-3 font-semibold ${Number(x.oos_net_profit) >= 0 ? "text-emerald-400" : "text-rose-400"}`}>₹{Number(x.oos_net_profit).toFixed(2)}</td>
                      <td className="py-1 pr-3">₹{Number(x.net_profit).toFixed(2)}</td>
                      <td className="py-1 pr-3">₹{Number(x.total_charges).toFixed(2)}</td>
                      <td className="py-1 pr-3">{String(x.max_drawdown_pct)}%</td>
                      <td className="py-1 pr-3">{String(x.win_rate_pct ?? "N/A")}%</td>
                      <td className="py-1">{String(x.profit_factor ?? "N/A")}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </Panel>
      <Panel title="Auto-Paper Scheduler Health & Heartbeat" subtitle="Monitors continuous automated cycles, crash recovery, data freshness & rejected signals">
        <div className="grid grid-cols-2 gap-3 text-xs md:grid-cols-4">
          <div className="rounded-lg border border-terminal-border bg-terminal-surface p-3">
            <div className="text-terminal-muted">Scheduler Status</div>
            <div className="mt-1 font-semibold">
              <Badge variant={autoStatus?.running ? "good" : "warn"}>{autoStatus?.running ? "RUNNING" : "STOPPED"}</Badge>
              <span className="ml-2 text-slate-300">{String(autoStatus?.cycles_completed ?? 0)} cycles</span>
            </div>
            <div className="mt-1 text-[11px] text-slate-400">Failed: {String(autoStatus?.cycles_failed ?? 0)} • Recovered: {String(autoStatus?.restarts_recovered ?? 0)}</div>
          </div>
          <div className="rounded-lg border border-terminal-border bg-terminal-surface p-3">
            <div className="text-terminal-muted">Last Successful Cycle (IST)</div>
            <div className="mt-1 truncate font-mono text-[11px] text-sky-300">{String(autoStatus?.last_successful_cycle_ist ?? "None yet")}</div>
            <div className="mt-1 text-[11px] text-slate-400">Decision: {String(autoStatus?.last_decision ?? "IDLE")}</div>
          </div>
          <div className="rounded-lg border border-terminal-border bg-terminal-surface p-3">
            <div className="text-terminal-muted">Next Cycle (IST)</div>
            <div className="mt-1 truncate font-mono text-[11px] text-slate-100">{String(autoStatus?.next_cycle_ist ?? "Pending")}</div>
            <div className="mt-1 text-[11px] text-slate-400">Poll: {String(autoStatus?.poll_interval_seconds ?? 60)}s</div>
          </div>
          <div className="rounded-lg border border-terminal-border bg-terminal-surface p-3">
            <div className="text-terminal-muted">Feed &amp; Rejected Signals</div>
            <div className="mt-1 font-semibold text-amber-300">{String(autoStatus?.rejected_signals_count ?? 0)} rejected</div>
            <div className="mt-1 text-[11px] text-slate-400">Feed: {String(autoStatus?.last_data_status ?? "PENDING")} {autoStatus?.last_bar_age_seconds !== null && autoStatus?.last_bar_age_seconds !== undefined ? `(${String(autoStatus.last_bar_age_seconds)}s old)` : ""}</div>
          </div>
        </div>
        {Boolean(autoStatus?.last_error) && (
          <div className="mt-2 rounded border border-rose-500/40 bg-rose-500/10 px-3 py-1.5 text-[11px] text-rose-200">Last Error: {String(autoStatus?.last_error)}</div>
        )}
      </Panel>

      <Panel title="Official Sandbox & Demo Trading Account" subtitle={`Separate virtual INR ${Number(acc.starting_balance ?? 15000).toLocaleString("en-IN")} ledger — Upstox Sandbox (https://sandbox.upstox.com) with production URL hard-blocked`}>
        <div className="mb-3 flex flex-wrap items-center gap-2 text-xs">
          <Badge variant={demo?.execution_backend === "SANDBOX_EXECUTION" ? "good" : "warn"}>EXEC: {String(demo?.execution_backend ?? "LOADING")}</Badge>
          <Badge variant="simulated">DATA: {String(demo?.market_data_source ?? "SIMULATED_MARKET_DATA")}</Badge>
          <Badge variant="paper">SANDBOX: {String(sb.status ?? "CHECKING")}</Badge>
          <Badge variant="live">REAL MONEY: DISABLED</Badge>
          <button onClick={() => switchTo("PAPER")} className="ml-auto rounded-md bg-sky-500 px-3 py-1 font-semibold text-slate-950 hover:bg-sky-400">PAPER Mode</button>
          <button onClick={() => switchTo("BACKTEST")} className="rounded-md border border-terminal-border bg-terminal-surface px-3 py-1 font-semibold text-slate-200 hover:bg-slate-800">BACKTEST Mode</button>
          <span className="text-[11px] text-terminal-muted">Mode: {mode}</span>
        </div>
        {msg && <div className="mb-3 rounded-lg border border-sky-500/30 bg-sky-500/10 px-3 py-2 text-xs text-sky-200">{msg}</div>}
        <div className="grid grid-cols-2 gap-3 text-xs md:grid-cols-4">
          <div className="rounded-lg border border-terminal-border bg-terminal-surface p-3"><div className="text-terminal-muted">Starting Virtual Balance</div><div className="mt-1 font-semibold">₹{Number(acc.starting_balance ?? 15000).toLocaleString("en-IN")}</div></div>
          <div className="rounded-lg border border-terminal-border bg-terminal-surface p-3"><div className="text-terminal-muted">Available Balance</div><div className="mt-1 font-semibold text-sky-300">₹{Number(acc.available_balance ?? 15000).toLocaleString("en-IN")}</div></div>
          <div className="rounded-lg border border-terminal-border bg-terminal-surface p-3"><div className="text-terminal-muted">Invested / Charges</div><div className="mt-1 font-semibold">₹{Number(acc.invested_amount ?? 0).toFixed(2)} / ₹{Number(acc.trading_charges ?? 0).toFixed(2)}</div></div>
          <div className="rounded-lg border border-terminal-border bg-terminal-surface p-3"><div className="text-terminal-muted">Net P&amp;L / Win Rate</div><div className="mt-1 font-semibold">₹{Number(acc.net_pnl ?? 0).toFixed(2)} / {acc.win_rate_pct === null || acc.win_rate_pct === undefined ? "N/A" : `${acc.win_rate_pct}%`}</div></div>
        </div>
      </Panel>

      <Panel title={`Recent Rejected Signals (${rejections.length})`} subtitle="Explains exactly why automated setups were blocked by risk protection (stop loss is never narrowed)">
        {rejections.length === 0 ? (
          <EmptyState title="No rejected signals in current session buffer" description="During live IST market hours, every signal blocked by risk/budget/liquidity limits appears here with exact reason and planned loss." />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-[11px]">
              <thead className="border-b border-terminal-border text-terminal-muted">
                <tr>
                  <th className="py-1.5 pr-3">Time (IST)</th>
                  <th className="py-1.5 pr-3">Contract</th>
                  <th className="py-1.5 pr-3">Strategy</th>
                  <th className="py-1.5 pr-3">Planned Loss / Cap</th>
                  <th className="py-1.5 pr-3">Reasons</th>
                  <th className="py-1.5">Detail</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-terminal-border/60">
                {rejections.slice(0, 15).map((r, idx) => (
                  <tr key={idx}>
                    <td className="py-1.5 pr-3 font-mono text-slate-400">{String(r.timestamp_ist).slice(0, 19).replace("T", " ")}</td>
                    <td className="py-1.5 pr-3 font-semibold">{String(r.contract)}</td>
                    <td className="py-1.5 pr-3 text-sky-300">{String(r.strategy)}</td>
                    <td className="py-1.5 pr-3 tabular-nums text-rose-300">
                      {r.planned_loss_inr !== null && r.planned_loss_inr !== undefined ? `₹${Number(r.planned_loss_inr).toFixed(2)}` : "N/A"} / ₹{String(r.max_risk_inr)}
                    </td>
                    <td className="py-1.5 pr-3"><Badge variant="warn">{Array.isArray(r.reasons) ? r.reasons.join(", ") : String(r.reasons)}</Badge></td>
                    <td className="py-1.5 text-slate-300">{String(r.detail)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>

      <Panel title="Official Broker Sandbox Provider Evaluation" subtitle="Free official sandboxes prioritized; no paid subscriptions purchased">
        <div className="overflow-x-auto">
          <table className="w-full min-w-[680px] text-left text-xs">
            <thead className="border-b border-terminal-border text-terminal-muted">
              <tr><th className="py-2 pr-3">Broker</th><th className="py-2 pr-3">Official Sandbox?</th><th className="py-2 pr-3">Pricing</th><th className="py-2 pr-3">Supported Features</th><th className="py-2">Limitations</th></tr>
            </thead>
            <tbody className="divide-y divide-terminal-border/60">
              {evalRows.map((r) => (
                <tr key={String(r.broker)} className={r.selected ? "bg-sky-500/10" : ""}>
                  <td className="py-2 pr-3 font-semibold">{String(r.broker)} {Boolean(r.selected) && <Badge variant="good">SELECTED</Badge>}</td>
                  <td className="py-2 pr-3">{r.official_sandbox ? "YES" : "NO"}</td>
                  <td className="py-2 pr-3">{String(r.pricing)}</td>
                  <td className="py-2 pr-3 text-slate-300">{String(r.supports)}</td>
                  <td className="py-2 text-slate-400">{String(r.limitations)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <Panel title={`Active Demo Positions (${positions.length})`}>
          {positions.length === 0 ? <EmptyState title="No open demo positions" description="Automated demo entries appear here once activated." /> : <pre className="text-[11px]">{JSON.stringify(positions, null, 2)}</pre>}
        </Panel>
        <Panel title={`Demo Order History (${orders.length})`}>
          {orders.length === 0 ? <EmptyState title="No demo orders recorded" description="Sandbox & fallback demo orders are tracked separately from live." /> : <pre className="text-[11px]">{JSON.stringify(orders.slice(0, 10), null, 2)}</pre>}
        </Panel>
      </div>
    </div>
  );
}

export function LiveTradingScreen() {
  const [readiness, setReadiness] = useState<LiveReadiness | null>(null);
  const [health, setHealth] = useState<HealthDetailResponse | null>(null);
  const [errorMsg, setErrorMsg] = useState("");

  useEffect(() => {
    api.getLiveReadiness().then(setReadiness).catch(() => {});
    api.getHealthDetail().then(setHealth).catch(() => {});
  }, []);

  const testLock = async () => {
    setErrorMsg("");
    try {
      await api.requestModeChange("LIVE", "Manual lock test");
    } catch (e) {
      setErrorMsg(e instanceof Error ? e.message : "Live mode blocked.");
      api.getLiveReadiness().then(setReadiness).catch(() => {});
    }
  };

  return (
    <div className="space-y-4">
      <div className="rounded-xl border border-rose-500/45 bg-rose-500/10 p-4 text-xs text-rose-200">
        <div className="text-sm font-bold tracking-wide text-rose-300">LIVE TRADING IS DISABLED &amp; HARD-LOCKED</div>
        <p className="mt-1">
          No real broker orders can be placed. All 10 mandatory release gates (including 20+ trading days and 50–100 verified paper trades) are minimum prerequisites and must pass before live execution could ever be unlocked.
        </p>
      </div>

      {health && (
        <Panel title="System Health & Order Recovery Telemetry" subtitle={`DB: ${health.database.dialect} (${health.database.ping_latency_ms} ms) • Event Bus Published: ${health.event_bus.published_count} • Errors: ${health.event_bus.error_count}`}>
          <div className="grid grid-cols-2 gap-3 text-xs sm:grid-cols-4">
            <div className="rounded-lg border border-terminal-border bg-terminal-surface p-3">
              <div className="text-terminal-muted">Platform Health</div>
              <div className="mt-1 font-bold text-emerald-400">{health.status}</div>
            </div>
            <div className="rounded-lg border border-terminal-border bg-terminal-surface p-3">
              <div className="text-terminal-muted">Release Gates Passed</div>
              <div className="mt-1 font-bold text-amber-300">{health.release_gates_passed} / {health.release_gates_total}</div>
            </div>
            <div className="rounded-lg border border-terminal-border bg-terminal-surface p-3">
              <div className="text-terminal-muted">Open Recoverable Orders</div>
              <div className="mt-1 font-bold text-slate-100">{health.order_recovery.open_orders_count}</div>
            </div>
            <div className="rounded-lg border border-terminal-border bg-terminal-surface p-3">
              <div className="text-terminal-muted">UNKNOWN (Reconcile)</div>
              <div className="mt-1 font-bold text-slate-100">{health.order_recovery.unknown_orders_count}</div>
            </div>
          </div>
        </Panel>
      )}

      <Panel
        title="10 Mandatory Live Trading Release Gates"
        subtitle="Minimum prerequisites — NOT proof of future profitability"
        right={
          <button onClick={testLock} className="rounded-md border border-rose-500/50 bg-rose-500/20 px-3 py-1.5 text-xs font-semibold text-rose-200 hover:bg-rose-500/30">
            Verify Live Lock (Expected Block)
          </button>
        }
      >
        {errorMsg && (
          <div className="mb-3 rounded-lg border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-xs text-amber-200">
            Server Response (Blocked as Designed): {errorMsg}
          </div>
        )}
        <div className="space-y-2">
          {(health?.release_gates ?? []).map((g) => (
            <div key={g.gate} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-terminal-border bg-terminal-surface p-3 text-xs">
              <div>
                <div className="font-semibold text-slate-100">Gate {g.gate}: {g.name}</div>
                <div className="text-[11px] text-terminal-muted">{g.detail}</div>
              </div>
              <Badge variant={g.passed ? "good" : g.status === "IN_PROGRESS" || g.status === "PARTIAL" ? "warn" : "bad"}>{g.status}</Badge>
            </div>
          ))}
          {!health && readiness?.gates.map((g) => (
            <div key={g.id} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-terminal-border bg-terminal-surface p-3 text-xs">
              <div>
                <div className="font-semibold text-slate-100">{g.label}</div>
                <div className="text-[11px] text-terminal-muted">{g.detail}</div>
              </div>
              <Badge variant={g.passed ? "good" : "bad"}>{g.passed ? "PASSED" : "LOCKED"}</Badge>
            </div>
          ))}
        </div>
      </Panel>
    </div>
  );
}
